"""Compare our North-East figures with the survey files IOM itself publishes under CC BY.

Downloads two public files from the Humanitarian Data Exchange into a folder you name, adds up
people per local area and compares them with the private silver table. Writes counts only.

    uv run --with openpyxl python check_open_licence.py DOWNLOAD_FOLDER
"""

import hashlib
import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

DATASET = "nigeria-site-assessment-data"
PAGE = f"https://data.humdata.org/dataset/{DATASET}"
API = f"https://data.humdata.org/api/3/action/package_show?id={DATASET}"
SERIES = "Lake Chad Basin Crisis"
ROUNDS = (51, 52)
WANTED = ("Location Type", "LGA Pcode", "Number of Individuals")
OUT = Path("evaluation/open-licence-check.json")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return bytes(response.read())


def main(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    package = json.loads(fetch(API))["result"]
    files = {r["name"]: r["url"] for r in package["resources"]}
    silver = pd.read_parquet("data/silver/idp.parquet")
    silver = silver[(silver["operation"] == SERIES) & (silver["admin_level"] == 2)]
    rounds = []
    for number in ROUNDS:
        url = files[f"DTM Nigeria Site Assessment Round {number}"]
        path = folder / f"round-{number}.xlsx"
        if not path.exists():
            path.write_bytes(fetch(url))
        table = pd.read_excel(
            path, sheet_name=0, engine="openpyxl", usecols=lambda c: str(c).strip() in WANTED
        )
        table.columns = [str(c).strip() for c in table.columns]
        table = table[table["Location Type"] == "IDP Location"]
        codes = table["LGA Pcode"].str.replace("NGA", "NG", regex=False)
        theirs = table["Number of Individuals"].groupby(codes).sum()
        ours = silver[silver["round"] == number].set_index("admin_code")["idps"]
        both = pd.concat([ours, theirs], axis=1, keys=["ours", "theirs"])
        rounds.append(
            {
                "round": number,
                "file": url,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "areas": len(both),
                "areas_identical": int((both["ours"] == both["theirs"]).sum()),
            }
        )
    result = {
        "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": PAGE,
        "publisher": package["organization"]["title"],
        "licence": package["license_title"],
        "rounds": rounds,
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))
    return 0 if all(r["areas"] == r["areas_identical"] for r in rounds) else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
