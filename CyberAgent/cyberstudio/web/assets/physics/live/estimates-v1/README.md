# Object parameters · v1

[CyberStudio, by CyberOrigin](https://github.com/CyberOrigin2077/CyberStudio) • [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

This supplement adds simulation estimates to 25 published objects. Match both the **object key** and an entry in **scenes** before comparing values. The original model, parameter report and replay keep their original settings. The JSON files are opt-in comparisons. Each file can be used independently.

## Solid bodies

Dry mass excludes liquid. Component volumes cover solid material only. Material names and densities describe assumptions for a specific construction. A surface finish may correspond to several materials. The spatula uses a solid shaft and grip. The key set has moving links, so its combined mass has no single fixed inertia tensor.

Centers use metres and tensors use kg·m² about the center of mass. The matrix follows the local XYZ axes specified in each record. Compare local body dimensions before changing frames. The presentation mesh can use a different origin and rotation. If the new frame has rotation R and translation t, transform the center as R c + t and the tensor as R I Rᵀ. Recompute the tensor when changing geometry or adding a payload.

The plate uses a refitted shell with alternate construction scenarios. Its kinetic friction applies to free sliding against the recorded tabletop. The biscuit uses a uniform cylinder with an assumed mass. The eggplant uses separate tissue layers and assumed mechanical constants.

## Liquids

For the two wine bottles, the visible arrival of liquid and an assumed delay constrain the initial fill. The reported range varies detection settings and delay over two to six frames. It omits geometry uncertainty. The timing score describes overlap of subsequent flow events in the same take. Keep the plum estimate exploratory given its weaker timing agreement.

The initial total uses the archived shell and the new fill. For cooking wine the alternative glass and PET shells are mutually exclusive. Replace the archived shell only when testing an alternative. Add liquid mass once. When a fluid solver supplies the liquid, assign only dry mass to the container.

For the flask, dispenser and ladle, onset angles summarize a visible event window and depend on outlet, pose and fill. They do not specify a universal threshold.

[Download all 25 parameter files](https://huggingface.co/datasets/cyberorigin/Real2Sim_Physics/resolve/61f162ba25ca3797ff64c7f1235a620ffecc5a05/releases/object-estimates-v1/object-estimates-v1.zip?download=true)
