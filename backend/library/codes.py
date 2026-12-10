from django.utils.html import escape
from django.utils.safestring import mark_safe

CODE39_TABLE = {
    '0': 'nnnwwnwnn', '1': 'wnnwnnnnw', '2': 'nnwwnnnnw', '3': 'wnwwnnnnn',
    '4': 'nnnwwnnnw', '5': 'wnnwwnnnn', '6': 'nnwwwnnnn', '7': 'nnnwnnwnw',
    '8': 'wnnwnnwnn', '9': 'nnwwnnwnn', 'A': 'wnnnnwnnw', 'B': 'nnwnnwnnw',
    'C': 'wnwnnwnnn', 'D': 'nnnnwwnnw', 'E': 'wnnnwwnnn', 'F': 'nnwnwwnnn',
    'G': 'nnnnnwwnw', 'H': 'wnnnnwwnn', 'I': 'nnwnnwwnn', 'J': 'nnnnwwwnn',
    'K': 'wnnnnnnww', 'L': 'nnwnnnnww', 'M': 'wnwnnnnwn', 'N': 'nnnnwnnww',
    'O': 'wnnnwnnwn', 'P': 'nnwnwnnwn', 'Q': 'nnnnnnwww', 'R': 'wnnnnnwwn',
    'S': 'nnwnnnwwn', 'T': 'nnnnwnwwn', 'U': 'wwnnnnnnw', 'V': 'nwwnnnnnw',
    'W': 'wwwnnnnnn', 'X': 'nwnnwnnnw', 'Y': 'wwnnwnnnn', 'Z': 'nwwnwnnnn',
    '-': 'nwnnnnwnw', '.': 'wwnnnnwnn', ' ': 'nwwnnnwnn', '$': 'nwnwnwnnn',
    '/': 'nwnwnnnwn', '+': 'nwnnnwnwn', '%': 'nnnwnwnwn', '*': 'nwnnwnwnn',
}


def render_barcode_svg(code: str, width: int = 280, height: int = 68) -> str:
    """Render an ISO/IEC 16388 Code 39 scannable SVG barcode with crisp integer bar widths."""
    cleaned = ''.join(ch for ch in (code or '').strip().upper() if ch in CODE39_TABLE and ch != '*')
    if not cleaned:
        return ''

    encoded = f"*{cleaned}*"
    narrow = 2
    wide = 6  # Exact 3:1 wide-to-narrow ratio for reliable 1D scanning
    quiet = 20
    bar_h = height - 18

    bars = []
    x = quiet
    for char_idx, ch in enumerate(encoded):
        pattern = CODE39_TABLE[ch]
        for elem_idx, symbol in enumerate(pattern):
            w = wide if symbol == 'w' else narrow
            if elem_idx % 2 == 0:
                bars.append(f'<rect x="{x}" y="4" width="{w}" height="{bar_h}" fill="#000000"/>')
            x += w
        if char_idx < len(encoded) - 1:
            x += narrow

    total_w = x + quiet
    safe_label = escape(cleaned)
    svg = (
        f'<svg viewBox="0 0 {total_w} {height}" width="{width}" height="{height}" '
        f'shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="Barcode {safe_label}">'
        f'<rect width="{total_w}" height="{height}" fill="#ffffff"/>'
        f'{"".join(bars)}'
        f'<text x="{total_w // 2}" y="{height - 3}" text-anchor="middle" '
        f'font-family="monospace" font-size="11" font-weight="700" fill="#000000">{safe_label}</text>'
        f'</svg>'
    )
    return mark_safe(svg)


# --- Pure-Python ISO/IEC 18004 QR Code Encoder (Versions 1-L .. 5-L, Byte Mode) ---

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, factor)
        poly = next_poly
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


# (version, size, num_blocks, data_per_block, ec_per_block, alignment_centers)
_QR_VERSIONS_L = [
    (1, 21, 1, 19, 7, []),
    (2, 25, 1, 34, 10, [6, 18]),
    (3, 29, 1, 55, 15, [6, 22]),
    (4, 33, 1, 80, 20, [6, 26]),
    (5, 37, 1, 108, 26, [6, 30]),
    (6, 41, 2, 68, 18, [6, 34]),
    (7, 45, 2, 78, 20, [6, 22, 38]),
    (8, 49, 2, 97, 24, [6, 24, 42]),
    (9, 53, 2, 116, 30, [6, 26, 46]),
]

_VERSION_INFO_BITS = {
    7: 0x07C94,
    8: 0x085BC,
    9: 0x09A99,
}

_MASK_FUNCS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: ((r * c) % 2) + ((r * c) % 3) == 0,
    lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
    lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
]

_FORMAT_L = [0x77C4, 0x72F3, 0x7DAA, 0x789D, 0x662F, 0x6318, 0x6C41, 0x6976]


def _place_finder(grid, reserved, row: int, col: int, size: int) -> None:
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = row + dr, col + dc
            if 0 <= r < size and 0 <= c < size:
                reserved[r][c] = True
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    dark = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    grid[r][c] = 1 if dark else 0
                else:
                    grid[r][c] = 0


def _place_alignment(grid, reserved, r_center: int, c_center: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = r_center + dr, c_center + dc
            reserved[r][c] = True
            dark = max(abs(dr), abs(dc)) in (0, 2)
            grid[r][c] = 1 if dark else 0


def _place_version_info(grid, reserved, size: int, ver: int) -> None:
    vbits = _VERSION_INFO_BITS.get(ver)
    if vbits is None:
        return
    for i in range(18):
        bit = (vbits >> i) & 1
        r = i // 3
        c = i % 3
        grid[r][size - 11 + c] = bit
        reserved[r][size - 11 + c] = True
        grid[size - 11 + c][r] = bit
        reserved[size - 11 + c][r] = True


def _apply_format(grid, size: int, mask_id: int) -> None:
    bits = _FORMAT_L[mask_id]
    for i in range(6):
        bit = (bits >> (14 - i)) & 1
        grid[8][i] = bit
        grid[size - 1 - i][8] = bit
    grid[8][7] = (bits >> 8) & 1
    grid[size - 7][8] = (bits >> 8) & 1
    grid[8][8] = (bits >> 7) & 1
    grid[8][size - 8] = (bits >> 7) & 1
    grid[7][8] = (bits >> 6) & 1
    grid[8][size - 7] = (bits >> 6) & 1
    for i in range(6):
        bit = (bits >> (5 - i)) & 1
        grid[5 - i][8] = bit
        grid[8][size - 6 + i] = bit


def _penalty(grid, size: int) -> int:
    score = 0
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    dark = sum(sum(row) for row in grid)
    total = size * size
    pct = (dark * 100) / total
    score += int(abs(pct - 50) // 5) * 10
    return score


def build_qr_matrix(text: str) -> list[list[int]]:
    """Build an ISO/IEC 18004 Level-L Byte-mode QR code module matrix (Versions 1–9)."""
    raw_bytes = (text or '').encode('utf-8')[:230]
    if not raw_bytes:
        return []

    chosen = None
    for ver, size, n_blocks, data_per_blk, ec_per_blk, align_centers in _QR_VERSIONS_L:
        total_data = n_blocks * data_per_blk
        if len(raw_bytes) <= total_data - 2:
            chosen = (ver, size, n_blocks, data_per_blk, ec_per_blk, align_centers)
            break
    if chosen is None:
        ver, size, n_blocks, data_per_blk, ec_per_blk, align_centers = _QR_VERSIONS_L[-1]
        raw_bytes = raw_bytes[:(n_blocks * data_per_blk) - 2]
    else:
        ver, size, n_blocks, data_per_blk, ec_per_blk, align_centers = chosen

    total_data_cw = n_blocks * data_per_blk
    bits: list[int] = []
    bits.extend([0, 1, 0, 0])  # Byte mode
    for shift in range(7, -1, -1):
        bits.append((len(raw_bytes) >> shift) & 1)
    for b in raw_bytes:
        for shift in range(7, -1, -1):
            bits.append((b >> shift) & 1)
    max_bits = total_data_cw * 8
    for _ in range(min(4, max_bits - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = [
        sum(bits[i + k] << (7 - k) for k in range(8))
        for i in range(0, len(bits), 8)
    ]
    pad_cycle = (0xEC, 0x11)
    pad_idx = 0
    while len(codewords) < total_data_cw:
        codewords.append(pad_cycle[pad_idx % 2])
        pad_idx += 1

    # Split into blocks and interleave data + error-correction codewords
    data_blocks = [
        codewords[b * data_per_blk:(b + 1) * data_per_blk]
        for b in range(n_blocks)
    ]
    ec_blocks = [_rs_encode(blk, ec_per_blk) for blk in data_blocks]

    all_cw = []
    for i in range(data_per_blk):
        for blk in data_blocks:
            all_cw.append(blk[i])
    for i in range(ec_per_blk):
        for ec in ec_blocks:
            all_cw.append(ec[i])

    stream = []
    for cw in all_cw:
        for shift in range(7, -1, -1):
            stream.append((cw >> shift) & 1)

    base = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    _place_finder(base, reserved, 0, 0, size)
    _place_finder(base, reserved, 0, size - 7, size)
    _place_finder(base, reserved, size - 7, 0, size)

    for i in range(8, size - 8):
        reserved[6][i] = True
        reserved[i][6] = True
        val = 1 if i % 2 == 0 else 0
        base[6][i] = val
        base[i][6] = val

    for r_c in align_centers:
        for c_c in align_centers:
            if (r_c <= 8 and c_c <= 8) or (r_c <= 8 and c_c >= size - 9) or (r_c >= size - 9 and c_c <= 8):
                continue
            _place_alignment(base, reserved, r_c, c_c)

    if ver >= 7:
        _place_version_info(base, reserved, size, ver)

    # Dark module & reserve format areas
    base[size - 8][8] = 1
    reserved[size - 8][8] = True
    for i in range(9):
        reserved[8][i] = True
        reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
    for i in range(7):
        reserved[size - 1 - i][8] = True

    # Zig-zag data placement
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    base[r][c] = stream[bit_idx] if bit_idx < len(stream) else 0
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_grid = None
    best_score = None
    for mask_id, mask_fn in enumerate(_MASK_FUNCS):
        cand = [list(row) for row in base]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and mask_fn(r, c):
                    cand[r][c] ^= 1
        _apply_format(cand, size, mask_id)
        sc = _penalty(cand, size)
        if best_score is None or sc < best_score:
            best_score = sc
            best_grid = cand

    return best_grid


def render_qr_svg(text: str, size_px: int = 128) -> str:
    """Render a crisp, phone-camera-scannable SVG QR code with 4-module quiet zone."""
    matrix = build_qr_matrix(text)
    if not matrix:
        return ''
    n = len(matrix)
    quiet = 4
    total = n + quiet * 2
    rects = []
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                rects.append(f'<rect x="{c + quiet}" y="{r + quiet}" width="1" height="1"/>')
    safe_label = escape(text)
    svg = (
        f'<svg viewBox="0 0 {total} {total}" width="{size_px}" height="{size_px}" '
        f'shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="QR Code {safe_label}">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<g fill="#000000">{"".join(rects)}</g>'
        f'</svg>'
    )
    return mark_safe(svg)

