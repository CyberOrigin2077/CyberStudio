"""PPO settings, starting from mjlab's Mjlab-Lift-Cube-Yam runner config."""

from mjlab.rl import RslRlModelCfg, RslRlOnPolicyRunnerCfg, RslRlPpoAlgorithmCfg


def lunchbox_ppo_runner_cfg(init_std: float = 0.7, entropy_coef: float = 0.003, max_iterations: int = 5_000,
                            experiment_name: str = "wuji2_lunchbox_lift") -> RslRlOnPolicyRunnerCfg:
    """Defaults reproduce lb-m1-v4."""
    return RslRlOnPolicyRunnerCfg(
        actor=RslRlModelCfg(
            hidden_dims=(512, 256, 128),
            activation="elu",
            obs_normalization=True,
            distribution_cfg={"class_name": "GaussianDistribution", "init_std": init_std, "std_type": "scalar"},
        ),
        critic=RslRlModelCfg(hidden_dims=(512, 256, 128), activation="elu", obs_normalization=True),
        algorithm=RslRlPpoAlgorithmCfg(
            value_loss_coef=1.0,
            use_clipped_value_loss=True,
            clip_param=0.2,
            entropy_coef=entropy_coef,  # v2 0.005: entropy ran away (ISSUE-015); v3 0.001: exploration died (ISSUE-018)
            num_learning_epochs=5,
            num_mini_batches=4,
            learning_rate=1.0e-3,
            schedule="adaptive",
            gamma=0.99,
            lam=0.95,
            desired_kl=0.01,
            max_grad_norm=1.0,
        ),
        clip_actions=1.0,  # bounds wrist speed; unclipped actions let v1 slam the arm at >1 m/s
        experiment_name=experiment_name,
        save_interval=200,
        num_steps_per_env=24,
        max_iterations=max_iterations,
    )
