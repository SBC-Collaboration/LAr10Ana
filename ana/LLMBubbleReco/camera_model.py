"""Camera models: triangulation (2D->3D) and reprojection (3D->2D).

'data'   : the SBC-25 calibration in ana/Reconstruction3D.py (getProjMat, inches;
           triangulate_multi_cam_LS returns mm). Used for real runs.
'render' : per-view 3x4 DLT matrices fitted to the Mitsuba renders (render units, cm),
           stored in render_camera.json (built by training.py). The renders were not made
           with the data calibration (best similarity transform into getProjMat leaves
           ~22 px residuals), so they need their own matrices.
Both models use the same linear least-squares DLT triangulation as
Reconstruction3D.triangulate_multi_cam_LS.
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # ana/
from Reconstruction3D import getProjMat, triangulate_multi_cam_LS  # noqa: E402

RENDER_CAMERA_JSON = os.path.join(HERE, "render_camera.json")


def dlt_fit(X, u):
    """Fit a 3x4 projection matrix from 3D points X (N,3) and pixels u (N,2)."""
    A = []
    for (x, y, z), (a, b) in zip(X, u):
        A.append([x, y, z, 1, 0, 0, 0, 0, -a * x, -a * y, -a * z, -a])
        A.append([0, 0, 0, 0, x, y, z, 1, -b * x, -b * y, -b * z, -b])
    P = np.linalg.svd(np.asarray(A, float))[2][-1].reshape(3, 4)
    return P / np.linalg.norm(P[2, :3])


def project_P(P, X):
    X = np.atleast_2d(X)
    h = np.c_[X, np.ones(len(X))] @ P.T
    return h[:, :2] / h[:, 2:]


def triangulate_P(Ps, px):
    """Ps: {cam: 3x4}; px: {cam: (x, y)} (NaN entries skipped). Returns X in the P units."""
    A = []
    for c, (x, y) in px.items():
        if np.isnan(x) or np.isnan(y):
            continue
        P = Ps[c]
        A.append(x * P[2] - P[0])
        A.append(y * P[2] - P[1])
    if len(A) < 4:
        return np.full(3, np.nan)
    X = np.linalg.svd(np.asarray(A))[2][-1]
    return X[:3] / X[3]


class CameraModel:
    def __init__(self, kind="data"):
        self.kind = kind
        if kind == "data":
            self.P = {c: getProjMat(c) for c in (1, 2, 3)}
            self.unit = "mm"
        elif kind == "render":
            with open(RENDER_CAMERA_JSON) as f:
                d = json.load(f)
            self.P = {int(c): np.array(m) for c, m in d["P"].items()}
            self.unit = d.get("unit", "cm")
        else:
            raise ValueError(kind)

    def triangulate(self, px):
        """px: {cam: (x, y)} -> 3D point (mm for data, render units for render)."""
        if self.kind == "data":
            v = np.full(6, np.nan)
            for c, xy in px.items():
                v[2 * c - 2:2 * c] = xy
            return np.asarray(triangulate_multi_cam_LS(v), float)
        return triangulate_P(self.P, px)

    def project(self, cam, X):
        X = np.atleast_2d(np.asarray(X, float))
        if self.kind == "data":
            X = X / 25.4
        return project_P(self.P[cam], X)

    def reproj_errors(self, px):
        """Triangulate px, reproject, return (X, {cam: error px})."""
        X = self.triangulate(px)
        err = {}
        for c, (x, y) in px.items():
            if np.any(np.isnan(X)) or np.isnan(x):
                err[c] = np.nan
            else:
                err[c] = float(np.hypot(*(self.project(c, X)[0] - (x, y))))
        return X, err
