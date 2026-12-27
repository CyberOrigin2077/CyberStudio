"""Common dynamics checks and independent task-specific checks."""

TASK_FLAGS = frozenset(("power_state_modelled", "adhesive_or_assembly_modelled"))

GROUPS = {
    "simulation": {"passive_dynamics", "full_clock", "independent_replay"},
    "object_motion": {
        "position_rmse_25mm",
        "endpoint_20mm",
        "path_50mm",
        "rotation_rmse_20deg",
        "final_rotation_25deg",
        "lift_error_15mm",
    },
    "contact": {"loaded_contact", "motion_needs_contact"},
    "penetration": {"peak_overlap_1_5mm", "p95_overlap_0_75mm"},
    "load_and_actuation": {
        "sampled_hand_force_80n",
        "step_hand_force_80n",
        "native_joint_excursion_under_0_5deg",
        "limited_control",
        "native_torque",
        "no_forearm_support",
    },
    "mechanisms": set(TASK_FLAGS),
    "completion": {"closed_loop_completion"},
}
