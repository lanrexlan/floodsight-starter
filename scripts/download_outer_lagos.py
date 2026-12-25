"""
Download the elevation and land-cover tiles for Badagry, Epe and Ibeju-Lekki.

    python download_outer_lagos.py

Needs only Python: no packages, account or key. Three files, saved in a folder
called outer_lagos_data next to this script. Sources: Copernicus DEM GLO-30 and
ESA WorldCover 2021, from their public download servers.
"""
import shutil
import sys
import urllib.request
from pathlib import Path

DEM = "https://copernicus-dem-30m.s3.amazonaws.com/{0}/{0}.tif"
FILES = [
    DEM.format("Copernicus_DSM_COG_10_N06_00_E002_00_DEM"),
    DEM.format("Copernicus_DSM_COG_10_N06_00_E004_00_DEM"),
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N06E000_Map.tif",
]


def main():
    folder = Path(__file__).resolve().parent / "outer_lagos_data"
    folder.mkdir(exist_ok=True)
    for number, url in enumerate(FILES, 1):
        target = folder / url.rsplit("/", 1)[1]
        if target.exists():
            print(f"{number} of {len(FILES)}: already here, {target.name}")
            continue
        print(f"{number} of {len(FILES)}: downloading {target.name}")
        part = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as source, open(part, "wb") as out:
            shutil.copyfileobj(source, out, 1 << 20)
            expected = source.headers.get("Content-Length")
        if expected and part.stat().st_size != int(expected):
            raise OSError("the download stopped early; please run this again")
        part.replace(target)
    print(f"Done. Saved in {folder}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(f"Download failed: {error}")
