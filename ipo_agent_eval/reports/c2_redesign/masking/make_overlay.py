"""Create a versioned C2 packet overlay from approved re-identification clue substitutions."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


PACKETS = ("C2_기본.md", "C2_가짜이름.md", "C2_진짜이름.md")
PARAGRAPH = re.compile(r"^(\[C2-p\d+\] \[[^\]\r\n]+\] )(.*?)(\r?\n|$)", re.MULTILINE)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def redact(packet, substitutions):
    pattern = re.compile("|".join(re.escape(token) for token in sorted(substitutions, key=len, reverse=True)))
    counts = Counter()
    paragraphs = []

    def replace_token(match):
        original = match.group()
        counts[original] += 1
        return substitutions[original]

    def replace_body(match):
        prefix, body, newline = match.groups()
        updated = body if body.startswith("### ") else pattern.sub(replace_token, body)
        if updated != body:
            paragraphs.append(prefix[1 : prefix.index("]")])
        return prefix + updated + newline

    updated = PARAGRAPH.sub(replace_body, packet)
    if [x[0] for x in PARAGRAPH.findall(packet)] != [x[0] for x in PARAGRAPH.findall(updated)]:
        raise ValueError("Paragraph IDs or subject labels changed")
    return updated, dict(counts), paragraphs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("dictionary", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest-name", default="overlay_manifest.json")
    args = parser.parse_args()
    if Path(args.manifest_name).name != args.manifest_name:
        raise ValueError("Manifest name must be a file basename")

    entries = json.loads(args.dictionary.read_text(encoding="utf-8"))["cases"]
    manifest = {}
    packet_count = 0
    for folder, entry in entries.items():
        substitutions = entry["substitutions"]
        if not substitutions:
            manifest[folder] = {"clue_source": entry["clue_source"], "status": "unchanged", "reason": entry["reason"]}
            continue
        if any(not key or key == value for key, value in substitutions.items()):
            raise ValueError(f"Empty or unchanged substitution in {folder}")
        source = args.dataset / "cases" / folder
        case_output = args.output / "cases" / folder
        files = []
        for name in PACKETS:
            before = (source / name).read_bytes()
            after, counts, paragraphs = redact(before.decode("utf-8"), substitutions)
            files.append((name, before, after.encode("utf-8"), counts, paragraphs))
        _, _, _, first_counts, first_paragraphs = files[0]
        if set(first_counts) != set(substitutions):
            raise ValueError(f"Substitution missing from {folder}: {sorted(set(substitutions) - set(first_counts))}")
        if any(counts != first_counts or paragraphs != first_paragraphs for _, _, _, counts, paragraphs in files):
            raise ValueError(f"C2 conditions would change asymmetrically in {folder}")
        manifest[folder] = {
            "clue_source": entry["clue_source"],
            "status": "amended",
            "substitution_counts": first_counts,
            "changed_paragraph_ids": first_paragraphs,
            "packets": {name: {"before": digest(before), "after": digest(after)} for name, before, after, _, _ in files},
        }
        packet_count += len(files)
        case_output.mkdir(parents=True, exist_ok=True)
        for name, _, after, _, _ in files:
            target = case_output / name
            if target.exists() and target.read_bytes() != after:
                raise ValueError(f"Existing version differs: {target}")
            target.write_bytes(after)

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / args.manifest_name).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Reviewed {len(manifest)} cases and wrote {packet_count} overlay packets.")


if __name__ == "__main__":
    main()
