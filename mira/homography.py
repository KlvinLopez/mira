"""Map gaze past the tracked screen onto the other screens.

Tobii reports where your line of sight crosses the *plane* of the screen it is
set up for, and keeps reporting past its edges (x = 1.1 is a bit to the right
of it). Another screen, even tilted or offset, is a plane too, and while your
head stays about where it was, a plane-to-plane perspective map (a
homography: 8 numbers) turns those extended coordinates into that screen's
pixels. Four or more targets you look at on a screen are enough to fit it.

Pure Python: a 3x3 matrix fitted by least squares (DLT with h33 = 1).
"""

from __future__ import annotations

Matrix = list[list[float]]


def apply(h: Matrix, x: float, y: float) -> tuple[float, float]:
    d = h[2][0] * x + h[2][1] * y + h[2][2]
    return (h[0][0] * x + h[0][1] * y + h[0][2]) / d, (h[1][0] * x + h[1][1] * y + h[1][2]) / d


def fit(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> Matrix:
    """Least-squares homography taking each src point to its dst point (at least 4 pairs)."""
    if len(src) != len(dst) or len(src) < 4:
        raise ValueError("a homography needs at least 4 point pairs")
    # Normalise both sides (Hartley) so pixels and 0..1 units weigh the same.
    ts, src_n = _normalise(src)
    td, dst_n = _normalise(dst)
    rows, rhs = [], []
    for (x, y), (u, v) in zip(src_n, dst_n):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rhs.append(u)
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs.append(v)
    a = _solve_least_squares(rows, rhs)
    hn = [[a[0], a[1], a[2]], [a[3], a[4], a[5]], [a[6], a[7], 1.0]]
    h = _matmul(_inverse3(td), _matmul(hn, ts))
    s = h[2][2]
    return [[v / s for v in row] for row in h]


def fit_affine(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> Matrix:
    """Least-squares affine map (6 numbers: no perspective), as a 3x3 matrix. Steadier with few, noisy points."""
    if len(src) != len(dst) or len(src) < 3:
        raise ValueError("an affine map needs at least 3 point pairs")
    ts, src_n = _normalise(src)
    rows = [[x, y, 1.0] for x, y in src_n]
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    a = _gauss(ata, [sum(r[i] * u for r, (u, _) in zip(rows, dst)) for i in range(3)])
    b = _gauss(ata, [sum(r[i] * v for r, (_, v) in zip(rows, dst)) for i in range(3)])
    return _matmul([a, b, [0.0, 0.0, 1.0]], ts)


def residuals(h: Matrix, src, dst) -> list[float]:
    return [((apply(h, *s)[0] - u) ** 2 + (apply(h, *s)[1] - v) ** 2) ** 0.5 for s, (u, v) in zip(src, dst)]


def leave_one_out(src, dst, fitter=None) -> list[float]:
    """Error at each point when the map is fitted without it: an honest guess of real accuracy."""
    fitter = fitter or fit
    if len(src) < 5:
        return []
    out = []
    for i in range(len(src)):
        h = fitter(src[:i] + src[i + 1 :], dst[:i] + dst[i + 1 :])
        u, v = apply(h, *src[i])
        out.append(((u - dst[i][0]) ** 2 + (v - dst[i][1]) ** 2) ** 0.5)
    return out


# -- small linear algebra ---------------------------------------------------
def _normalise(pts):
    n = len(pts)
    cx = sum(p[0] for p in pts) / n
    cy = sum(p[1] for p in pts) / n
    mean_d = sum(((p[0] - cx) ** 2 + (p[1] - cy) ** 2) ** 0.5 for p in pts) / n or 1.0
    s = 2**0.5 / mean_d
    t = [[s, 0, -s * cx], [0, s, -s * cy], [0, 0, 1]]
    return t, [((p[0] - cx) * s, (p[1] - cy) * s) for p in pts]


def _solve_least_squares(rows, rhs):
    n = len(rows[0])
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(n)] for i in range(n)]
    atb = [sum(r[i] * b for r, b in zip(rows, rhs)) for i in range(n)]
    return _gauss(ata, atb)


def _gauss(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("the points do not pin down a map (are they all on one line?)")
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] for i in range(n)]


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _inverse3(m):
    (a, b, c), (d, e, f), (g, h, i) = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    return [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]
