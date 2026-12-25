"""
Download only the part of the land-cover map that covers Badagry (a few MB).

    python download_badagry_landcover.py

Needs only Python: no packages, account or key. If the connection drops, run it
again: finished pieces are kept. The full file is over 100 MB. It is stored in
separate squares, so this reads its index and then fetches only the 20 squares
it needs. Source: ESA WorldCover 2021 (CC BY 4.0).
"""
import struct
import sys
import time
import urllib.request
import zlib
from pathlib import Path

URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N06E000_Map.tif"
WEST, SOUTH, EAST, NORTH = 2.66, 6.34, 3.00, 6.55  # Badagry west of 3 degrees, and its surroundings
SIZES = {3: ("H", 2), 4: ("I", 4), 12: ("d", 8)}


def fetch(url, start, length):
    """One piece of the file, with retries."""
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{start + length - 1}"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206:
                    raise OSError("the server did not accept a partial request")
                data = response.read()
            if len(data) == length:
                return data
            raise OSError("the piece arrived incomplete")
        except Exception as error:
            if attempt == 5:
                raise
            print(f"  problem ({error}); trying again")
            time.sleep(3 * (attempt + 1))


def main(url=URL, bounds=(WEST, SOUTH, EAST, NORTH), folder=None):
    folder = Path(folder) if folder else Path(__file__).resolve().parent / "outer_lagos_data"
    pieces = folder / "badagry_pieces"
    pieces.mkdir(parents=True, exist_ok=True)

    head = fetch(url, 0, 65536)
    if head[:4] != b"II*\0":
        raise OSError("unexpected file format")
    start = struct.unpack("<I", head[4:8])[0]
    tags = {}
    for i in range(struct.unpack_from("<H", head, start)[0]):
        tag, kind, count, value = struct.unpack_from("<HHII", head, start + 2 + 12 * i)
        if kind in SIZES:
            code, size = SIZES[kind]
            if count * size <= 4:
                tags[tag] = struct.unpack_from(f"<{count}{code}", head, start + 2 + 12 * i + 8)
            else:
                block = head[value:value + count * size]
                tags[tag] = struct.unpack(f"<{count}{code}", block if len(block) == count * size else fetch(url, value, count * size))
    side, pixel = tags[322][0], tags[33550][0]
    left, top = tags[33922][3], tags[33922][4]
    across = -(-tags[256][0] // side)
    if tags[259][0] != 8 or tags[317][0] != 1:
        raise OSError("unexpected compression")
    west, south, east, north = bounds
    last_col = min(int((east - left) / pixel - 0.5) // side, across - 1)
    cols = range(int((west - left) / pixel) // side, last_col + 1)
    rows = range(int((top - north) / pixel) // side, int((top - south) / pixel) // side + 1)

    data = []
    for row in rows:
        for col in cols:
            index = row * across + col
            path = pieces / f"{row}_{col}.z"
            if not path.exists() or path.stat().st_size != tags[325][index]:
                print(f"Piece {len(data) + 1} of {len(rows) * len(cols)} ({tags[325][index] // 1024} KB)")
                piece = fetch(url, tags[324][index], tags[325][index])
                if len(zlib.decompress(piece)) != side * side:
                    raise OSError("a piece is damaged; please run this again")
                path.write_bytes(piece)
            data.append(path.read_bytes())

    # Write the pieces out as a small map file in the same format.
    entries, extra = [], b""
    table = 8 + 2 + 12 * 14 + 4

    def add(tag, kind, values):
        nonlocal extra
        code, size = SIZES[kind]
        packed = struct.pack(f"<{len(values)}{code}", *values)
        if len(packed) <= 4:
            entries.append(struct.pack("<HHI", tag, kind, len(values)) + packed.ljust(4, b"\0"))
        else:
            entries.append(struct.pack("<HHII", tag, kind, len(values), table + len(extra)))
            extra += packed

    count = len(data)
    first = table + 8 * count + 24 + 48 + 32  # after the lists written below
    offsets = [first + sum(map(len, data[:i])) for i in range(count)]
    for tag, value in ((256, len(cols) * side), (257, len(rows) * side), (258, 8), (259, 8), (262, 1), (277, 1), (317, 1),
                       (322, side), (323, side)):
        add(tag, 4 if tag in (256, 257) else 3, [value])
    add(324, 4, offsets)
    add(325, 4, [len(d) for d in data])
    add(33550, 12, [pixel, pixel, 0.0])
    add(33922, 12, [0.0, 0.0, 0.0, left + cols[0] * side * pixel, top - rows[0] * side * pixel, 0.0])
    add(34735, 3, [1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326])  # WGS 84
    out = folder / "worldcover_badagry.tif"
    out.write_bytes(b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", len(entries)) + b"".join(entries)
                    + b"\0" * 4 + extra + b"".join(data))
    print(f"Done. Saved {out} ({out.stat().st_size // 1024} KB)")
    return out


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(f"Download failed: {error}. Run this again to continue.")
