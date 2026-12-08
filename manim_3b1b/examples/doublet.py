"""双胶合消色差物镜的两变量优化算例（给“阻尼最小二乘”动画用，全部为实际计算）。

镜头：BK7 + F2 胶合，f = 100 mm，入瞳直径 25 mm（F/4），厚度 6 / 3 mm。
变量：c1（第一面曲率）、c2（胶合面曲率）；c3 由近轴焦距 = 100 mm 解出。
残差：全口径与 0.707 口径的轴向球差（mm）、F–C 近轴位置色差（mm）。评价函数 = 残差平方和。
导数用差分求（早期程序的做法）。
"""
import math
import numpy as np
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from optics import trace, paraxial_bfl_efl

ND = dict(BK7=(1.51680, 1.52238, 1.51432), F2=(1.62004, 1.63208, 1.61503))   # d, F, C
T1, T2, H, F = 6.0, 3.0, 12.5, 100.0


def solve_c3(c1, c2):
    y, u, n = 1.0, 0.0, 1.0
    for c, n2, t in [(c1, ND['BK7'][0], 0.0), (c2, ND['F2'][0], T1)]:
        y = y + u * t
        u = (n * u - y * c * (n2 - n)) / n2
        n = n2
    y = y + u * T2
    return (n * u + 1.0 / F) / (y * (1.0 - n))


def surfs(c1, c2, k=0):
    c3 = solve_c3(c1, c2)
    return [(0.0, c1, ND['BK7'][k]), (T1, c2, ND['F2'][k]), (T1 + T2, c3, 1.0)]


def resid(x):
    s = surfs(x[0], x[1], 0)
    bfl, _ = paraxial_bfl_efl(s)
    out = []
    for h in (H, 0.707 * H):
        tr = trace(s, -10.0, h, 0.0)
        if tr is None or abs(math.tan(tr['u'])) < 1e-9:
            return None
        out.append(tr['z'] - tr['y'] / math.tan(tr['u']) - (T1 + T2) - bfl)
    bF = paraxial_bfl_efl(surfs(x[0], x[1], 1))[0]
    bC = paraxial_bfl_efl(surfs(x[0], x[1], 2))[0]
    out.append(bF - bC)
    return np.array(out)


def merit(x):
    r = resid(x)
    return None if r is None else float(r @ r)


def jac(x, h=1e-6):
    r0 = resid(x)
    J = np.zeros((len(r0), 2))
    for j in range(2):
        xp = np.array(x, float)
        xp[j] += h
        J[:, j] = (resid(xp) - r0) / h
    return r0, J


def run_ls(x0, n=3):
    """不加阻尼的最小二乘（Gauss–Newton）。返回 [(x, merit 或 None)]。"""
    x = np.array(x0, float)
    path = [(x.copy(), merit(x))]
    for _ in range(n):
        r, J = jac(x)
        x = x - np.linalg.solve(J.T @ J, J.T @ r)
        m = merit(x)
        path.append((x.copy(), m))
        if m is None:
            break
    return path


def run_dls(x0, n=40, damp0=1.0):
    """阻尼最小二乘：解 (JᵀJ + λI) Δ = −Jᵀr；评价函数变大就加大 λ 重算，变小就减小 λ。"""
    x = np.array(x0, float)
    path = [(x.copy(), merit(x), None)]
    f = damp0
    for _ in range(n):
        r, J = jac(x)
        A, g = J.T @ J, J.T @ r
        base = float(np.mean(np.diag(A)))
        while True:
            xn = x - np.linalg.solve(A + f * base * np.eye(2), g)
            m = merit(xn)
            if m is not None and m < path[-1][1]:
                break
            f *= 4
            if f > 1e12:
                return path
        path.append((xn.copy(), m, f))
        x = xn
        f = max(f / 3, 1e-9)
    return path


if __name__ == '__main__':
    x0 = (0.008, -0.028)
    print('LS ', [(round(float(a[0]), 4), round(float(a[1]), 4), m) for a, m in run_ls(x0)])
    p = run_dls(x0, 60)
    for i, (a, m, f) in enumerate(p):
        if i < 10 or i % 10 == 0 or i == len(p) - 1:
            print(i, round(float(a[0]), 5), round(float(a[1]), 5), f'{m:.4g}', f, 'c3', round(solve_c3(*a), 5), 'resid', np.round(resid(a), 4))
