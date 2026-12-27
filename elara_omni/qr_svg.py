"""Pure-Python ISO/IEC 18004 Byte-Mode QR Code SVG Generator (Offline, Zero External Deps).

Generates strictly ISO-compliant, high-contrast scannable QR codes (Versions 1..10,
ECC Level L, Mask 0, 4-module quiet zone) locally so private Host pairing URLs &
tokens NEVER leave the user's machine.
"""

from __future__ import annotations

# Version -> (size, total_data_bytes, ec_per_blk, g1_blks, g1_data, g2_blks, g2_data, align, vbits)
_VER_SPEC: dict[
    int, tuple[int, int, int, int, int, int, int, tuple[int, ...], int]
] = {
    1: (21, 19, 7, 1, 19, 0, 0, (), 0),
    2: (25, 34, 10, 1, 34, 0, 0, (6, 18), 0),
    3: (29, 55, 15, 1, 55, 0, 0, (6, 22), 0),
    4: (33, 80, 20, 1, 80, 0, 0, (6, 26), 0),
    5: (37, 108, 26, 1, 108, 0, 0, (6, 30), 0),
    6: (41, 136, 18, 2, 68, 0, 0, (6, 34), 0),
    7: (45, 156, 20, 2, 78, 0, 0, (6, 22, 38), 0x07C94),
    8: (49, 194, 24, 2, 97, 0, 0, (6, 24, 42), 0x085BC),
    9: (53, 232, 30, 2, 116, 0, 0, (6, 26, 46), 0x09A99),
    10: (57, 274, 18, 2, 68, 2, 69, (6, 28, 50), 0x0A4D3),
}

# Format bits for ECC-L (01) + Mask 0 (000) after BCH(15,5) + XOR 0x5412 => 0x77C4
_FORMAT_L_MASK0 = 0x77C4


def _gf_mul(a: int, b: int) -> int:
    res = 0
    for _ in range(8):
        if b & 1:
            res ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1D
        b >>= 1
    return res


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    root = 1
    for _ in range(degree):
        nxt = [0] * (len(poly) + 1)
        for i, coef in enumerate(poly):
            nxt[i] ^= coef
            nxt[i + 1] ^= _gf_mul(coef, root)
        poly = nxt
        root = _gf_mul(root, 2)
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data) :]


def _encode_codewords(text: str) -> tuple[int, list[int]]:
    raw = text.encode("utf-8")
    ver = 10
    for v, sp in _VER_SPEC.items():
        hdr_bytes = 2 if v <= 9 else 3
        if len(raw) + hdr_bytes <= sp[1]:
            ver = v
            break
    _, data_cap, ec_per_blk, g1_blks, g1_data, g2_blks, g2_data, _, _ = _VER_SPEC[ver]
    hdr_bytes = 2 if ver <= 9 else 3
    raw = raw[: max(1, data_cap - hdr_bytes)]

    bits: list[int] = []

    def _push(val: int, width: int) -> None:
        for i in range(width - 1, -1, -1):
            bits.append((val >> i) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(raw), 8 if ver <= 9 else 16)
    for b in raw:
        _push(b, 8)
    # Terminator + byte alignment
    for _ in range(min(4, data_cap * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits), 8)]
    pad_toggle = (0xEC, 0x11)
    idx = 0
    while len(data_bytes) < data_cap:
        data_bytes.append(pad_toggle[idx & 1])
        idx += 1

    d_blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1_blks):
        d_blocks.append(data_bytes[pos : pos + g1_data])
        pos += g1_data
    for _ in range(g2_blks):
        d_blocks.append(data_bytes[pos : pos + g2_data])
        pos += g2_data
    e_blocks = [_rs_encode(blk, ec_per_blk) for blk in d_blocks]

    interleaved: list[int] = []
    max_d = max(len(b) for b in d_blocks)
    for i in range(max_d):
        for blk in d_blocks:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_per_blk):
        for blk in e_blocks:
            interleaved.append(blk[i])
    return ver, interleaved


def build_qr_matrix(text: str) -> list[list[bool]]:
    ver, codewords = _encode_codewords(text)
    size, _, _, _, _, _, _, align, vbits = _VER_SPEC[ver]
    mat: list[list[bool]] = [[False] * size for _ in range(size)]
    func: list[list[bool]] = [[False] * size for _ in range(size)]

    def _set(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = val
            func[r][c] = True

    def _finder(tr: int, tc: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = tr + dr, tc + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                on = (
                    (0 <= dr <= 6 and dc in (0, 6))
                    or (0 <= dc <= 6 and dr in (0, 6))
                    or (2 <= dr <= 4 and 2 <= dc <= 4)
                )
                _set(r, c, on)

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    # Alignment patterns
    for ar in align:
        for ac in align:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    on = max(abs(dr), abs(dc)) != 1
                    _set(ar + dr, ac + dc, on)

    # Timing patterns
    for i in range(8, size - 8):
        if not func[6][i]:
            _set(6, i, i % 2 == 0)
        if not func[i][6]:
            _set(i, 6, i % 2 == 0)

    # Dark module & format reserve
    _set(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(8):
        func[8][size - 1 - i] = True
        func[size - 1 - i][8] = True

    # Version info blocks for Version >= 7 (two 3x6 areas near top-right & bottom-left)
    if ver >= 7 and vbits:
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a = i // 3
            b = size - 11 + (i % 3)
            _set(a, b, bit)
            _set(b, a, bit)

    # Place data bits + Mask 0 ((r + c) % 2 == 0)
    all_bits = [(cw >> k) & 1 for cw in codewords for k in range(7, -1, -1)]
    bi = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not func[r][c]:
                    bit = bool(all_bits[bi]) if bi < len(all_bits) else False
                    bi += 1
                    if (r + c) % 2 == 0:
                        bit = not bit
                    mat[r][c] = bit
        col -= 2
        up = not up

    # Write 15-bit format string (ECC-L, Mask 0)
    fbits = [bool((_FORMAT_L_MASK0 >> i) & 1) for i in range(15)]
    for i in range(6):
        mat[8][i] = fbits[14 - i]
    mat[8][7] = fbits[8]
    mat[8][8] = fbits[7]
    mat[7][8] = fbits[6]
    for i in range(6):
        mat[5 - i][8] = fbits[5 - i]
    for i in range(8):
        mat[8][size - 1 - i] = fbits[i]
    for i in range(7):
        mat[size - 1 - i][8] = fbits[14 - i]
    return mat


def qr_svg_bytes(text: str, *, scale: int = 6, border: int = 4) -> bytes:
    mat = build_qr_matrix(text)
    n = len(mat)
    dim = (n + 2 * border) * scale
    rects: list[str] = []
    for r, row in enumerate(mat):
        for c, on in enumerate(row):
            if on:
                x = (c + border) * scale
                y = (r + border) * scale
                rects.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}"/>')
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#000000">{"".join(rects)}</g></svg>'
    )
    return svg.encode("utf-8")
