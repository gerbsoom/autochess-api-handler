"""Build the offline hero and item catalog from pinned static sources."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "data" / "catalog" / "catalog.json"
SOURCES_PATH = ROOT / "catalog_sources.json"
LOCALIZATION_LINE = re.compile(r'^\s*"([^"]+)"\s+"((?:[^"\\]|\\.)*)"')


def source_files(sources, directory, download):
    files = {}
    for source in sources.values():
        for path, digest in source["files"].items():
            filename = Path(path).name
            if download:
                url = f'https://raw.githubusercontent.com/{source["repository"]}/{source["commit"]}/{path}'
                with urlopen(url, timeout=30) as response:
                    content = response.read()
            else:
                content = (directory / filename).read_bytes()
            if sha256(content).hexdigest() != digest:
                raise ValueError(f"{filename}: SHA-256 does not match the pinned source")
            files[filename] = content
    return files


def localization(content):
    """Read the single-line quoted name tokens in the pinned Valve files."""
    names = {}
    for line in content.decode("utf-8-sig").splitlines():
        match = LOCALIZATION_LINE.match(line)
        if match:
            token, value = match.groups()
            names[token.lower()] = value.replace(r'\"', '"').replace("\u00ad", "")
    return names


def named_fields(token, german, english):
    key = token.removeprefix("#").lower()
    fields = {"name_token": token}
    if key.startswith("dac_contraption_name_") and key not in german and key not in english:
        key = "dac_name_" + key.removeprefix("dac_contraption_name_")
        fields["localization_token"] = key
    fields.update(name_de=german.get(key), name_en=english.get(key))
    return fields


def index_by_id(rows):
    indexed = {}
    for row in rows:
        ident = row["id"]
        if type(ident) is not int or ident <= 0 or ident in indexed:
            raise ValueError(f"Invalid or duplicate ID {ident!r} for {row['key']}")
        indexed[ident] = row
    return indexed


def build_catalog(files, sources, import_date):
    heroes = json.loads(files["underlords_heroes.json"])["heroes"]
    item_sets = json.loads(files["items.json"])
    keyword_names = json.loads(files["synergy_keyword_mappings.json"])["keyword_mappings"]
    german = localization(files["dac_german.txt"])
    english = localization(files["dac_english.txt"])
    keywords = index_by_id(
        {"id": int(ident), "key": name, **named_fields(f"#dac_synergy_{name}", german, english)}
        for ident, name in keyword_names.items()
    )
    units = index_by_id(
        {"id": row["id"], "key": key,
         **named_fields(row["displayName"], german, english),
         "kind": "placeable" if row["dota_unit_name"].startswith("build_") else "hero",
         "draft_tier": row["draftTier"], "gold_cost": row["goldCost"],
         "keyword_ids": row["keywords"]}
        for key, row in heroes.items()
    )
    for unit in units.values():
        if set(unit["keyword_ids"]) - keywords.keys():
            raise ValueError(f"Unknown alliance ID for {unit['key']}")

    items = {}
    for set_name, definitions in item_sets.items():
        variants = index_by_id(
            {"id": row["id"], "key": key, "set": set_name,
             **named_fields(row["displayName"], german, english),
             "tier": row["tier"], "type": row["type"], "description_token": row["description"]}
            for key, row in definitions.items()
        )
        for ident, variant in variants.items():
            items.setdefault(ident, {})[set_name] = variant

    return {
        "manifest": {
            "schema_version": 1,
            "import_date": import_date.isoformat(),
            "field_status": "static",
            "active_set": None,
            "ranked_availability": None,
            "sources": sources,
        },
        "units": units,
        "items": items,
        "keywords": keywords,
    }


def write_catalog(path, catalog):
    output = json.dumps(catalog, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", newline="\n", delete=False) as file:
            temporary = Path(file.name)
            file.write(output)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source-dir", type=Path, help="directory with the pinned files by basename")
    source.add_argument("--download", action="store_true", help="fetch the pinned files for this import")
    parser.add_argument("--output", type=Path, default=CATALOG_PATH)
    parser.add_argument("--import-date", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    sources = json.loads(SOURCES_PATH.read_bytes())
    try:
        files = source_files(sources, args.source_dir, args.download)
        catalog = build_catalog(files, sources, args.import_date)
        write_catalog(args.output, catalog)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Catalog import failed: {error}\n")
    variant_count = sum(len(variants) for variants in catalog["items"].values())
    print(f"{len(catalog['units'])} units, {len(catalog['items'])} items "
          f"({variant_count} variants), {len(catalog['keywords'])} keywords -> {args.output}")


if __name__ == "__main__":
    main()
