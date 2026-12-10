"""Record the pre-grasp state from the validated scripted grasp (M0).

At t = 2.6 s the fingers have closed around the box but lifting has not
started. Prints finger joint angles and the box pose in the palm grasp-site
frame, to seed v4's pre-grasp resets.
"""
import os, json, runpy, sys
import numpy as np, mujoco
os.environ["RENDER"] = "0"
sys.argv = ["x", "0.8", "0.15"]
g = runpy.run_path("/tmp/m0_scripted_grasp_snap.py")
