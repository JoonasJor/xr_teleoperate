"""
Standalone tool to find and test Dex3 hand poses, for example a closed fist.

Joint order for each hand: thumb 0, thumb 1, thumb 2, middle 0, middle 1, index 0, index 1.

Stop the teleop program first, the tool publishes to the same hand command topics.

Usage:
    python teleop/utils/dex3_pose_tool.py --network-interface eth0

Commands:
    free              Release the motors (kp 0, small kd) so the fingers can be posed by hand.
    hold              Hold the fingers at their current positions.
    set q0 .. q6      Command the left hand to the 7 values, the right hand gets the mirrored values.
    setr q0 .. q6     Command the right hand only.
    setl q0 .. q6     Command the left hand only.
    print             Print the current finger positions of both hands.
    quit              Stop, the hands are left holding their last pose.
"""
import argparse
import os
import sys
import threading
import time

import numpy as np

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from unitree_sdk2py.core.channel import ChannelPublisher, ChannelSubscriber, ChannelFactoryInitialize
from unitree_sdk2py.idl.unitree_hg.msg.dds_ import HandCmd_, HandState_
from unitree_sdk2py.idl.default import unitree_hg_msg_dds__HandCmd_

from teleop.robot_control.robot_hand_unitree import (
    Dex3_Num_Motors, kTopicDex3LeftCommand, kTopicDex3RightCommand, kTopicDex3LeftState, kTopicDex3RightState,
    Dex3_1_Left_JointIndex, Dex3_1_Right_JointIndex,
)

JOINT_NAMES = ["thumb0", "thumb1", "thumb2", "middle0", "middle1", "index0", "index1"]
KP_HOLD, KD_HOLD = 1.5, 0.2
KD_FREE = 0.1


class Dex3PoseTool:
    def __init__(self, rate=100.0):
        self.rate = rate
        self.left_pub = ChannelPublisher(kTopicDex3LeftCommand, HandCmd_)
        self.left_pub.Init()
        self.right_pub = ChannelPublisher(kTopicDex3RightCommand, HandCmd_)
        self.right_pub.Init()
        self.left_sub = ChannelSubscriber(kTopicDex3LeftState, HandState_)
        self.left_sub.Init()
        self.right_sub = ChannelSubscriber(kTopicDex3RightState, HandState_)
        self.right_sub.Init()

        self.left_msg = self._make_msg(Dex3_1_Left_JointIndex)
        self.right_msg = self._make_msg(Dex3_1_Right_JointIndex)
        self.left_q = np.zeros(Dex3_Num_Motors)
        self.right_q = np.zeros(Dex3_Num_Motors)
        self.left_cmd = None
        self.right_cmd = None
        self.free = False
        self.lock = threading.Lock()

        self._read_state_blocking()
        self.hold_current()
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _make_msg(joint_index):
        msg = unitree_hg_msg_dds__HandCmd_()
        for joint in joint_index:
            msg.motor_cmd[joint].mode = (joint & 0x0F) | (0x01 << 4)
            msg.motor_cmd[joint].q = 0.0
            msg.motor_cmd[joint].dq = 0.0
            msg.motor_cmd[joint].tau = 0.0
            msg.motor_cmd[joint].kp = KP_HOLD
            msg.motor_cmd[joint].kd = KD_HOLD
        return msg

    def _read_state_blocking(self):
        while True:
            if self._read_state():
                return
            time.sleep(0.01)

    def _read_state(self):
        left, right = self.left_sub.Read(), self.right_sub.Read()
        if left is None or right is None:
            return False
        with self.lock:
            self.left_q = np.array([left.motor_state[j].q for j in Dex3_1_Left_JointIndex])
            self.right_q = np.array([right.motor_state[j].q for j in Dex3_1_Right_JointIndex])
        return True

    def hold_current(self):
        with self.lock:
            self.left_cmd, self.right_cmd = self.left_q.copy(), self.right_q.copy()
            self.free = False

    def set_free(self):
        with self.lock:
            self.free = True

    def set_pose(self, left=None, right=None):
        with self.lock:
            if left is not None:
                self.left_cmd = np.array(left, dtype=float)
            if right is not None:
                self.right_cmd = np.array(right, dtype=float)
            self.free = False

    def positions(self):
        with self.lock:
            return self.left_q.copy(), self.right_q.copy()

    def _loop(self):
        while True:
            start = time.time()
            self._read_state()
            with self.lock:
                free = self.free
                for msg, joints, cmd in ((self.left_msg, Dex3_1_Left_JointIndex, self.left_cmd),
                                         (self.right_msg, Dex3_1_Right_JointIndex, self.right_cmd)):
                    for idx, joint in enumerate(joints):
                        msg.motor_cmd[joint].q = float(cmd[idx])
                        msg.motor_cmd[joint].kp = 0.0 if free else KP_HOLD
                        msg.motor_cmd[joint].kd = KD_FREE if free else KD_HOLD
            self.left_pub.Write(self.left_msg)
            self.right_pub.Write(self.right_msg)
            time.sleep(max(0.0, 1.0 / self.rate - (time.time() - start)))


def format_pose(name, q):
    values = ", ".join(f"{v:.2f}" for v in q)
    return f"{name}: [{values}]"


def print_positions(tool):
    left, right = tool.positions()
    print("joint order:", ", ".join(JOINT_NAMES))
    print(format_pose("left ", left))
    print(format_pose("right", right))
    print("left x -1 (mirror):", format_pose("right", -left))


def main():
    parser = argparse.ArgumentParser(description="Find and test Dex3 hand poses.")
    parser.add_argument("--network-interface", type=str, default=None, help="DDS network interface, for example eth0")
    parser.add_argument("--rate", type=float, default=100.0, help="command publish rate in Hz")
    args = parser.parse_args()

    if args.network_interface:
        ChannelFactoryInitialize(0, args.network_interface)
    else:
        ChannelFactoryInitialize(0)

    tool = Dex3PoseTool(rate=args.rate)
    print(__doc__)
    print_positions(tool)

    while True:
        try:
            parts = input("> ").split()
        except (EOFError, KeyboardInterrupt):
            break
        if not parts:
            continue
        cmd, values = parts[0].lower(), parts[1:]
        if cmd in ("quit", "q", "exit"):
            break
        elif cmd == "free":
            tool.set_free()
            print("Motors released, pose the fingers by hand and use 'print'.")
        elif cmd == "hold":
            tool.hold_current()
            print("Holding current positions.")
        elif cmd == "print":
            print_positions(tool)
        elif cmd in ("set", "setl", "setr"):
            try:
                q = [float(v) for v in values]
                assert len(q) == Dex3_Num_Motors
            except (ValueError, AssertionError):
                print(f"Expected {Dex3_Num_Motors} numbers.")
                continue
            if cmd == "set":
                tool.set_pose(left=q, right=[-v for v in q])
            elif cmd == "setl":
                tool.set_pose(left=q)
            else:
                tool.set_pose(right=q)
            print("Pose set.")
        else:
            print("Unknown command.")


if __name__ == "__main__":
    main()
