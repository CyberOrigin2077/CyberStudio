"""Material tables of the two physics scenes.

`mu` is the sliding friction coefficient of the pair fingertip pad / material. `source` says where a number
comes from: "typical" is a mid-range handbook value for this class of material, not measured on our objects
or with our fingertip pads; "observed" is set to reproduce something seen on the real object.
Young's modulus and Poisson's ratio only enter the simulation for the soft bodies; rigid objects are rigid.
"""

MATERIALS = {
    # ---- chemistry lab ----
    "ptfe": dict(name="PTFE sheet", kind="rigid", density=2200, young=0.5e9, poisson=0.46, mu=0.12, color="#d3d6d2", rough=0.35, source="typical"),
    "steel": dict(name="Stainless steel 304, brushed", kind="rigid", density=7930, young=193e9, poisson=0.29, mu=0.55, color="#9aa1a8", rough=0.4, metal=1.0, source="typical"),
    "nitrile": dict(name="Nitrile rubber mat", kind="rigid", density=1000, young=4e6, poisson=0.49, mu=1.00, color="#22262b", rough=0.9, source="typical",
                    note="Simulated as rigid: at fingertip loads a 6 mm rubber mat indents by a few hundredths of a millimetre."),
    "glass": dict(name="Borosilicate glass", kind="rigid", density=2230, young=63e9, poisson=0.20, mu=0.70, color="#bfe3ee", rough=0.05, opacity=0.5, source="typical"),
    "silicone": dict(name="Silicone stopper, about Shore 20A", kind="soft", density=1100, young=500e3, poisson=0.45, mu=0.90, color="#d8643c", rough=0.6, source="typical",
                     note="Real silicone is nearly incompressible (Poisson 0.49+); 0.45 keeps linear tetrahedra from locking."),
    "sponge": dict(name="Polyurethane sponge, damp", kind="soft", density=370, young=30e3, poisson=0.15, mu=0.90, color="#e4c95a", rough=0.95, source="typical",
                   note="Density includes absorbed water. Foam is modelled as a homogeneous elastic solid, with no cell collapse plateau."),
    # ---- Christmas living room ----
    "wrap": dict(name="Coated wrapping paper", kind="rigid", density=900, young=3e9, poisson=0.30, mu=0.30, color="#b3261e", rough=0.3, source="typical"),
    "oak": dict(name="Varnished oak", kind="rigid", density=700, young=11e9, poisson=0.35, mu=0.45, color="#8a5a33", rough=0.45, source="typical"),
    "felt": dict(name="Wool felt", kind="rigid", density=300, young=1e6, poisson=0.20, mu=0.70, color="#1f5a3c", rough=1.0, source="typical",
                 note="Simulated as rigid: only its friction is represented."),
    "giftbox": dict(name="Gift box, greyboard with contents", kind="rigid", density=600, young=3e9, poisson=0.30, mu=0.30, color="#c8a13a", rough=0.5, source="typical",
                    note="Density is the mean of box and contents."),
    "plush": dict(name="Plush toy, effective soft solid", kind="soft", density=120, young=15e3, poisson=0.10, mu=0.80, color="#c9b8a4", rough=1.0, source="typical",
                  note="Fabric shell and fibre fill are replaced by one homogeneous elastic solid of matching overall softness."),
    "carton": dict(name="Corrugated carton", kind="rigid", density=None, young=None, poisson=None, mu=0.60, color="#b98d5e", rough=0.9, source="observed",
                   note="Crease modelled as dry friction with no spring-back, set so that a flap left open stays where it is, as seen on the real carton. "
                        "The torque value is chosen to reproduce that, it is not a measured torque. Masses are placeholders."),
    # ---- deformable bench ----
    "foam": dict(name="Soft foam slice", kind="soft", density=250, young=40e3, poisson=0.15, mu=0.80, color="#eadfc6", rough=0.95, source="assumed",
                 note="Stand-in for a soft slice such as bread. Stiffness and density are picked in the range of soft foams and bread crumb. "
                      "One elastic solid: it does not tear, crumble or keep a dent."),
}

SOURCES = {
    "typical": "Typical handbook value for this class of material. Not measured on our objects or with our fingertip pads.",
    "observed": "Set to reproduce behaviour seen on the real object. Not an instrumented measurement.",
    "assumed": "Placeholder picked in a plausible range. Not from a handbook and not measured.",
}
