---
screen: /attributes
summary: Read the matrix of 24 ways for one hand to take 16 objects, and run one cell again on your machine.
note: Laptop · 5 min · 24 ways to take 16 objects
nav: 6 · Read the hand attributes
time: 5 minutes
needs: Nothing to read the matrix. `numpy` and `mujoco` to run a cell
evidence: `physics_rollout` (CPU simulation, one machine)
kind: tutorial
---
# Read the hand attributes

Before asking whether a policy can learn a grasp, it helps to know which grasps work at all for this hand on this object. The hand attributes are that map: 24 named ways for one CyberDex hand to take an object from a table, each tried on 16 objects.

## Step 1 · Print the matrix

```bash
cyberstudio attributes
```

```text
Hand attributes  layer `pick` · evidence physics_rollout · in simulation

  24 ways for one CyberDex hand to take an object from a table, each tried on 16 objects of the
  package. A cell is one attribute on one object: close, lift 120 mm, hold 1 s. 128 of 384 cells
  could be tried; the other 256 say why not.

Held, of 20 trials per cell
                Pinch 2                  Tripod                   Pinch 5
                top         side         top         side         top         side
                NC NE WC WE NC NE WC WE  NC NE WC WE NC NE WC WE  NC NE WC WE NC NE WC WE
  Bottle         6 14  w  w  t  0  w  w  15 14  w  w  t  0  w  w   8  9  w  w  t  t  w  w   41.2%
  Bottle cap     7  0  6  0  t  t  t  t  18  0 18  0  t  t  t  t  16  t 17  t  t  t  t  t   41.0%
  Closure       18  0 18  0  t  t  t  t  19  0 15  0  t  t  t  t  16  4 14 10  t  t  t  t   47.5%
  ...
```

This needs nothing installed beyond the package: it reads the matrix that ships.

## Step 2 · Read one row

An attribute has four parts, and its name spells them: the **fingers** (pinch with 2, tripod, pinch with 5), the **approach** (from the top or the side), the **opening** (narrow or wide) and where the pads land (**centre** or **edge**). `tripod.top.narrow.centre` is three fingers from above, a narrow opening, on the centre of the object.

A number is how many of 20 trials held: the hand closed, lifted the object 120 mm and held it for one second. A letter says why a cell could not be tried at all, and the legend under the table spells each one out. A cell that cannot be tried is not a failed grasp, and the matrix keeps the two apart.

Take the bottle cap. From the top with a narrow opening on the centre, the tripod holds 18 of 20. On the edge it holds 0. From the side it cannot be tried. That is three different statements about one small object, and a policy that tries to learn the side grasp would be learning something the geometry does not allow.

## Step 3 · Run one cell again

```bash
cyberstudio attributes cell bottle-cap tripod.top.narrow.centre
```

```text
Bottle cap · tripod.top.narrow.centre  evidence physics_rollout

                             held      by pad friction               where the trials end
  default settings           4 of 20   0.3: 0  0.5: 1  0.7: 1  1: 2  16 lost while lifting, 4 held
  depth 15 mm, squeeze 5 mm  18 of 20  0.3: 3  0.5: 5  0.7: 5  1: 5  18 held, 2 lost while lifting

  The fingers close on 31.6 mm. The setting is the one the shipped matrix chose.

  Same counts as the shipped matrix.
```

It took a few seconds on the laptop this was written on. Three things are in that answer:

- The 20 trials are five at each of four pad frictions. The friction is **swept, not measured**, so the answer shows how the count splits across it.
- The cell was tried with default settings and with the settings the matrix chose. The difference between 4 and 18 is how deep the fingers go and how hard they squeeze.
- The last line compares your run with the matrix that ships. Here they agree.

## Step 4 · Open the screen

```bash
cyberstudio run --open       # then open /attributes
```

The screen shows the same matrix with a picture of every cell and a clip of the ones that were tried. Click a cell to read its trials, and run it again from the page.

Two more commands, for when you need them:

```bash
cyberstudio attributes cell <object> <attribute> --search    # search its settings again as well
cyberstudio attributes matrix --out pick.json                # the whole matrix again: minutes, on every core
```

## What this showed, and what it did not

It showed which scripted grasps hold in a CPU simulation, on one machine, and that one cell repeats there. It is a first look in simulation before the real hand: the servo gains are placeholders and the pad friction is swept, not measured. It covers picking up from a table only. Placing, an object on an object and two hands are not in the matrix.

Next: [Build the static copy](static-copy.md). The matrix is described in full under [CyberPhysics](../modules/cyberphysics.md).
