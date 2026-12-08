"""最小的子午面球面光线追迹（纯 numpy，不依赖 CODE V / optiland）。

面用 (顶点 z, 曲率 c, 面后折射率 n) 描述。光线用 (z, y, 方向角 u) 描述，u 为与光轴夹角（弧度）。
"""
import math
import numpy as np

# Cooke 三片式样例（f = 50 mm，F/5）。数据与 optiland 自带样例 CookeTriplet 相同（SK16 / F2 / SK16，d 线折射率）。
COOKE = dict(
    R=[22.01359, -435.76044, -22.21328, 20.29192, 79.6836, -18.39533],
    z=[0.0, 3.25896, 9.26651, 10.26648, 15.01689, 17.96897],
    n=[1.62041, 1.0, 1.62004, 1.0, 1.62041, 1.0],
    semi=[9.5, 9.5, 5.6, 5.6, 7.5, 7.5],
    image_z=60.17675,
    stop=3,
)


def trace(surfs, z0, y0, u0, n0=1.0):
    """surfs: [(z_vertex, c, n_after)]；返回每个面的交点、入射角、折射角和最终光线。全反射或不相交时返回 None。"""
    z, y, u, n = z0, y0, u0, n0
    hits = []
    for zv, c, n2 in surfs:
        dz, dy = math.cos(u), math.sin(u)
        if abs(c) < 1e-12:
            t = (zv - z) / dz
            pz, py = zv, y + t * dy
            nz, ny = -1.0, 0.0
        else:
            R = 1.0 / c
            cz = zv + R
            oz, oy = z - cz, y
            b = oz * dz + oy * dy
            cc = oz * oz + oy * oy - R * R
            disc = b * b - cc
            if disc < 0:
                return None
            sq = math.sqrt(disc)
            t = -b - sq if R > 0 else -b + sq
            pz, py = z + t * dz, y + t * dy
            nz, ny = (pz - cz) / R, py / R          # 指向曲率中心反方向
            if nz * dz + ny * dy > 0:
                nz, ny = -nz, -ny                   # 让法线朝向入射一侧
        mz, my = -nz, -ny                           # 顺着光线方向的法线
        sini = mz * dy - my * dz                    # 带符号：入射方向 = 把 m 旋转 i
        sinr = n * sini / n2
        if abs(sinr) > 1:
            return None
        cosr = math.sqrt(1 - sinr * sinr)
        dz2 = mz * cosr - my * sinr                 # 折射方向 = 把 m 旋转 r
        dy2 = mz * sinr + my * cosr
        hits.append(dict(z=pz, y=py, normal=(nz, ny), i=math.asin(max(-1, min(1, sini))), r=math.asin(sinr),
                         n1=n, n2=n2, d_in=(dz, dy), d_out=(dz2, dy2)))
        z, y, u, n = pz, py, math.atan2(dy2, dz2), n2
    return dict(hits=hits, z=z, y=y, u=u)


def cooke_surfs():
    return [(z, 1.0 / R, n) for z, R, n in zip(COOKE['z'], COOKE['R'], COOKE['n'])]


def paraxial_bfl_efl(surfs, n0=1.0):
    """近轴：返回 (后焦距 自最后一面顶点, 焦距)。"""
    y, u, n = 1.0, 0.0, n0
    for k, (zv, c, n2) in enumerate(surfs):
        if k > 0:
            y = y + u * (zv - surfs[k - 1][0])
        u = (n * u - y * c * (n2 - n)) / n2
        n = n2
    return -y / u, -1.0 / u
