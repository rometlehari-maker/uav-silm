"""Geo-referencing.

Project an image pixel to a ground latitude/longitude using the aircraft's GPS
position, barometric/GPS altitude above the ground, attitude (roll/pitch/yaw)
and the camera's mounting and field of view. This turns "there is a combine at
pixel (812, 430)" into "there is a combine at 58.41732 N, 24.52031 E".

Assumptions (documented so the error budget is honest):
  * Flat local ground at the aircraft's launch elevation (``rel_alt`` is AGL).
    Over rolling terrain this introduces position error; a DEM lookup can be
    added later via ``ground_elevation_m``.
  * Pinhole camera, no lens distortion correction. The SIYI A2 Mini is fairly
    wide, so expect larger error toward the frame edges. Calibrate HFOV for best
    results.
  * Local tangent-plane (flat-Earth) conversion of metres to degrees. Fine over
    the few-km scale of one mission.

Accuracy is typically good to a few metres near the image centre at 80-120 m
AGL with a correct HFOV and attitude -- plenty to find the object again, not a
survey-grade fix.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

_EARTH_R = 6378137.0  # m, WGS-84 equatorial radius (local-tangent use)


def undistort_points(pts, K, D, P=None):
    """cv2.undistortPoints with enough iterations for strong wide-angle lenses
    (the default 5 leaves ~0.2 px error in the corners). Works on OpenCV 4
    (undistortPointsIter) and OpenCV 5 (criteria argument)."""
    import cv2
    crit = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-9)
    if hasattr(cv2, "undistortPointsIter"):
        return cv2.undistortPointsIter(pts, K, D, None, P, crit)
    try:
        return cv2.undistortPoints(pts, K, D, None, None, P, crit)
    except TypeError:
        return cv2.undistortPoints(pts, K, D, None, P)


@dataclass
class GroundPoint:
    lat: float
    lon: float
    slant_range: float  # m from camera to ground point
    valid: bool


class GeoReferencer:
    def __init__(self, cfg: dict, image_size: tuple[int, int] | None = None):
        # Horizontal field of view of the lens, degrees (used when no
        # calibration is given).
        # Defaults describe this airframe's camera (SIYI A2 mini: 160 deg
        # fisheye, 1920x1080) when neither the lens nor the FOV is configured.
        a2_default = "hfov_deg" not in cfg and "lens" not in cfg and not cfg.get("calibration")
        self.hfov = math.radians(float(cfg.get("hfov_deg", 160.0)))

        # Image size in pixels. Needed so vertical angles are right for
        # non-square (e.g. 16:9) frames.
        if image_size is None:
            image_size = (int(cfg.get("image_width", 1920)), int(cfg.get("image_height", 1080)))
        self.W, self.H = int(image_size[0]), int(image_size[1])

        # Intrinsics. Either from a calibration (tools/calibrate_camera.py),
        # scaled to the current resolution, or derived from hfov with square
        # pixels and a centred principal point.
        self.dist = None
        calib = cfg.get("calibration")
        # Lens model: "pinhole" (normal lenses, OpenCV k1..k3 distortion) or
        # "fisheye" (wide lenses such as the SIYI A2 mini's 160 deg; OpenCV
        # fisheye model when calibrated, else an ideal equidistant fisheye).
        self.lens = (calib or {}).get("model") or cfg.get("lens", "fisheye" if a2_default else "pinhole")
        if calib:
            sx = self.W / float(calib["width"])
            sy = self.H / float(calib["height"])
            K = np.array(calib["camera_matrix"], dtype=np.float64)
            self.fx, self.fy = K[0, 0] * sx, K[1, 1] * sy
            self.cx, self.cy = K[0, 2] * sx, K[1, 2] * sy
            d = calib.get("dist_coeffs")
            if d is not None:
                self.dist = np.array(d, dtype=np.float64).reshape(-1)
        elif self.lens == "fisheye":
            # equidistant: image radius = f * angle from the axis (radians)
            self.fx = self.fy = (self.W / 2.0) / (self.hfov / 2.0)
            self.cx, self.cy = self.W / 2.0, self.H / 2.0
        else:
            self.fx = self.fy = (self.W / 2.0) / math.tan(self.hfov / 2.0)
            self.cx, self.cy = self.W / 2.0, self.H / 2.0
        self.K = np.array([[self.fx, 0, self.cx], [0, self.fy, self.cy], [0, 0, 1.0]])
        # Camera mounting relative to the airframe body (FRD) frame.
        #   forward_tilt_deg = angle the optical axis is tilted down from the
        #   nose-forward direction. 90 = straight down (nadir), 0 = horizon.
        self.forward_tilt = math.radians(float(cfg.get("forward_tilt_deg", 90.0)))
        self.yaw_offset = math.radians(float(cfg.get("yaw_offset_deg", 0.0)))
        self.roll_offset = math.radians(float(cfg.get("roll_offset_deg", 0.0)))
        self.min_down = float(cfg.get("min_down_component", 0.05))
        self.ground_elevation_m = cfg.get("ground_elevation_m", None)

    # ------------------------------------------------------------------ #

    def _R_body_from_cam(self, tilt: float | None = None) -> np.ndarray:
        """Rotation taking a camera-optical vector into the body (FRD) frame.

        Optical frame: x=right, y=down-in-image, z=forward along the lens.
        Start from a nadir mount (lens pointing down, image-top = nose) and then
        tilt the lens up toward the nose by (90deg - forward_tilt).
        """
        # Nadir: optical x->body +y(right), optical y->body -x(aft), z->body +z(down)
        R_nadir = np.array([
            [0.0, -1.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0],
        ])
        # Tilt about body y-axis so the lens looks forward-down.
        a = (math.pi / 2.0) - (self.forward_tilt if tilt is None else tilt)  # 0 at nadir
        ca, sa = math.cos(a), math.sin(a)
        R_tilt = np.array([
            [ca, 0.0, sa],
            [0.0, 1.0, 0.0],
            [-sa, 0.0, ca],
        ])
        # Optional fixed yaw / roll mount offsets.
        cy, sy = math.cos(self.yaw_offset), math.sin(self.yaw_offset)
        R_yaw = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
        cr, sr = math.cos(self.roll_offset), math.sin(self.roll_offset)
        R_roll = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
        return R_yaw @ R_roll @ R_tilt @ R_nadir

    @staticmethod
    def _R_ned_from_body(roll: float, pitch: float, yaw: float) -> np.ndarray:
        """Standard aerospace 3-2-1 (yaw, pitch, roll) body->NED."""
        cphi, sphi = math.cos(roll), math.sin(roll)
        cth, sth = math.cos(pitch), math.sin(pitch)
        cpsi, spsi = math.cos(yaw), math.sin(yaw)
        return np.array([
            [cth * cpsi, sphi * sth * cpsi - cphi * spsi, cphi * sth * cpsi + sphi * spsi],
            [cth * spsi, sphi * sth * spsi + cphi * cpsi, cphi * sth * spsi - sphi * cpsi],
            [-sth,       sphi * cth,                        cphi * cth],
        ])

    def pixel_ray_cam(self, u_norm: float, v_norm: float) -> np.ndarray:
        """Unit ray in the camera-optical frame for a normalised pixel [0,1]
        (u across the width, v down the height)."""
        px, py = u_norm * self.W, v_norm * self.H
        if self.lens == "fisheye":
            if self.dist is not None:
                import cv2
                pt = np.array([[[px, py]]], dtype=np.float64)
                x, y = cv2.fisheye.undistortPoints(pt, self.K, self.dist.reshape(4, 1))[0, 0]
            else:
                dx, dy = (px - self.cx) / self.fx, (py - self.cy) / self.fy
                theta = math.hypot(dx, dy)          # angle from the optical axis
                if theta < 1e-12:
                    return np.array([0.0, 0.0, 1.0])
                s = math.sin(theta) / theta
                return np.array([dx * s, dy * s, math.cos(theta)])
        elif self.dist is not None and np.any(self.dist):
            pt = np.array([[[px, py]]], dtype=np.float64)
            x, y = undistort_points(pt, self.K, self.dist)[0, 0]
        else:
            x = (px - self.cx) / self.fx
            y = (py - self.cy) / self.fy
        v = np.array([x, y, 1.0])
        return v / np.linalg.norm(v)

    def ground_to_pixel(self, north: float, east: float, rel_alt: float,
                        roll: float, pitch: float, yaw: float, cam_tilt_deg: float | None = None):
        """Inverse projection: where does a flat-ground point, `north`/`east`
        metres from the point below the aircraft, appear in the image?
        Returns normalised (u, v) or None if it's behind the camera.
        (Pinhole: ignores k1..k3 distortion; used for tests and overlays.)"""
        d_ned = np.array([north, east, rel_alt])
        tilt = None if cam_tilt_deg is None else math.radians(cam_tilt_deg)
        R = self._R_ned_from_body(roll, pitch, yaw) @ self._R_body_from_cam(tilt)
        d_cam = R.T @ d_ned
        if d_cam[2] <= 1e-6:
            return None
        if self.lens == "fisheye":
            if self.dist is not None:
                import cv2
                xy = np.array([[[d_cam[0] / d_cam[2], d_cam[1] / d_cam[2]]]], dtype=np.float64)
                px, py = cv2.fisheye.distortPoints(xy, self.K, self.dist.reshape(4, 1))[0, 0]
            else:
                rxy = math.hypot(d_cam[0], d_cam[1])
                theta = math.atan2(rxy, d_cam[2])
                k = theta / rxy if rxy > 1e-12 else 0.0
                px = self.cx + self.fx * d_cam[0] * k
                py = self.cy + self.fy * d_cam[1] * k
            return px / self.W, py / self.H
        px = self.cx + self.fx * d_cam[0] / d_cam[2]
        py = self.cy + self.fy * d_cam[1] / d_cam[2]
        return px / self.W, py / self.H

    def project(
        self,
        u_norm: float,
        v_norm: float,
        lat: float,
        lon: float,
        rel_alt: float,
        roll: float,
        pitch: float,
        yaw: float,
        cam_tilt_deg: float | None = None,
    ) -> GroundPoint:
        """cam_tilt_deg: this frame's camera tilt (90 = straight down), e.g.
        from the gimbal; None = the fixed georef.forward_tilt_deg. With a
        horizon-stabilised gimbal pass pitch=0, since the gimbal cancels the
        aircraft's pitch."""
        if rel_alt <= 1.0:
            return GroundPoint(lat, lon, 0.0, False)

        ray_cam = self.pixel_ray_cam(u_norm, v_norm)
        R_bc = self._R_body_from_cam(None if cam_tilt_deg is None else math.radians(cam_tilt_deg))
        R_nb = self._R_ned_from_body(roll, pitch, yaw)
        ray_ned = R_nb @ (R_bc @ ray_cam)  # north, east, down

        down = ray_ned[2]
        if down < self.min_down:
            # Ray points at or above the horizon -> no ground intersection.
            return GroundPoint(lat, lon, 0.0, False)

        t = rel_alt / down  # slant range to flat ground
        north = t * ray_ned[0]
        east = t * ray_ned[1]

        dlat = math.degrees(north / _EARTH_R)
        dlon = math.degrees(east / (_EARTH_R * math.cos(math.radians(lat))))
        return GroundPoint(lat + dlat, lon + dlon, slant_range=t, valid=True)


def _ne_m(lat0: float, lon0: float, gp: GroundPoint) -> tuple[float, float]:
    """North/east metres of a ground point from (lat0, lon0)."""
    n = math.radians(gp.lat - lat0) * _EARTH_R
    e = math.radians(gp.lon - lon0) * _EARTH_R * math.cos(math.radians(lat0))
    return n, e


def ground_size(geo: GeoReferencer, box, lat: float, lon: float, rel_alt: float, roll: float,
                pitch: float, yaw: float, cam_tilt_deg: float | None = None):
    """Real size of a detection box on flat ground: (length_m, width_m), the
    longer side first, or None when an edge of the box does not reach the
    ground. Measured across the middle of the box (edge midpoints), so it is
    the size of the object seen from above, not of the box's diagonal.

    Error: +-1 pixel at the edges of a 13-pixel roe deer is ~15 %; tracking an
    animal over several frames and averaging brings that down. The box is
    upright in the picture, so an animal standing diagonally fills more of it:
    the length stays within ~10 %, the width is overstated (measuring the warm
    blob's own outline inside the box would fix that)."""
    x0, y0, x1, y1 = box
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    pts = [geo.project(u, v, lat, lon, rel_alt, roll, pitch, yaw, cam_tilt_deg=cam_tilt_deg)
           for u, v in ((x0, cy), (x1, cy), (cx, y0), (cx, y1))]
    if not all(p.valid for p in pts):
        return None
    ne = [_ne_m(lat, lon, p) for p in pts]
    across = math.dist(ne[0], ne[1])
    along = math.dist(ne[2], ne[3])
    return (max(across, along), min(across, along))
