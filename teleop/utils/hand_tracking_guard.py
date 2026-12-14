import numpy as np

import logging_mp
logger_mp = logging_mp.getLogger(__name__)


class HandTrackingGuard:
    """
    Holds the last trustworthy wrist pose and finger data of one hand while its tracking is unreliable.

    Data is rejected when it is not finite, the rotation is not a valid rotation, the finger data does not
    form a plausible hand, or the wrist position jumps further than max_step between two frames. After a jump
    the new position is only accepted once it has stayed stable for stable_frames frames, so the arm is not
    snapped to a position estimated by the headset for a hand it cannot see.
    """

    def __init__(self, name, max_step = 0.15, stable_frames = 10, hand_size_range = (0.08, 0.30)):
        self.name = name
        self.max_step = max_step
        self.stable_frames = stable_frames
        self.hand_size_range = hand_size_range
        self.holding = False
        self._last_wrist = None
        self._last_hand_pos = None
        self._candidate = None
        self._candidate_count = 0

    def _is_plausible(self, wrist_pose, hand_pos):
        wrist_pose = np.asarray(wrist_pose)
        hand_pos = np.asarray(hand_pos) if hand_pos is not None else None
        if wrist_pose.shape != (4, 4) or not np.all(np.isfinite(wrist_pose)):
            return False
        if abs(np.linalg.det(wrist_pose[:3, :3]) - 1.0) > 0.1:
            return False
        if hand_pos is None or hand_pos.shape != (25, 3) or not np.all(np.isfinite(hand_pos)):
            return False
        hand_size = np.linalg.norm(hand_pos[14] - hand_pos[0])
        return self.hand_size_range[0] <= hand_size <= self.hand_size_range[1]

    def _accept(self, wrist_pose, hand_pos):
        self._last_wrist = np.array(wrist_pose)
        self._last_hand_pos = np.array(hand_pos)
        self._candidate = None
        self._candidate_count = 0
        return True

    def _check(self, wrist_pose, hand_pos):
        if not self._is_plausible(wrist_pose, hand_pos):
            self._candidate = None
            self._candidate_count = 0
            return False
        if self._last_wrist is None:
            return self._accept(wrist_pose, hand_pos)
        position = np.asarray(wrist_pose)[:3, 3]
        if np.linalg.norm(position - self._last_wrist[:3, 3]) <= self.max_step:
            return self._accept(wrist_pose, hand_pos)
        if self._candidate is not None and np.linalg.norm(position - self._candidate) <= self.max_step:
            self._candidate_count += 1
        else:
            self._candidate_count = 1
        self._candidate = position
        if self._candidate_count >= self.stable_frames:
            return self._accept(wrist_pose, hand_pos)
        return False

    def update(self, wrist_pose, hand_pos):
        """Return (wrist_pose, hand_pos) to use, the last trustworthy ones while tracking is unreliable."""
        if self._check(wrist_pose, hand_pos):
            if self.holding:
                logger_mp.info(f"[{self.name} hand] tracking recovered.")
            self.holding = False
            return wrist_pose, hand_pos
        if self._last_wrist is None:
            return wrist_pose, hand_pos
        if not self.holding:
            logger_mp.warning(f"[{self.name} hand] tracking lost or jumped, holding last pose.")
        self.holding = True
        return self._last_wrist.copy(), self._last_hand_pos.copy()
