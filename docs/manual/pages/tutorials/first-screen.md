---
screen: /try
summary: One hand, one piece, one circle. Watch a grip fail, try another, then change only the standard and see the same motion judged again.
note: Browser · 2 min · one grasp, judged twice
nav: 1 · One task on the first screen
time: 2 minutes
needs: A browser. Nothing to install
evidence: `physics_rollout`, as a recording
kind: tutorial
---
# One task on the first screen

The first screen asks one question: can you get this piece inside the circle? It is the shortest way to see what CyberStudio measures and how it talks about a result.

You can do this tutorial on the [public copy](https://cyberorigin2077.github.io/CyberStudio/try/), or on your own machine at `http://127.0.0.1:8791/try` while `cyberstudio run` is up.

![The first screen: the first grip fails, the other passes, then the circle is made stricter and the same run fails while the hand stays still](/docs/readme/try.gif)

## Step 1 · Watch the grip that fails

Open the page and press play. A simulated CyberDex hand takes a small piece with three fingers, carries it and sets it down, following one recorded grasp of a person.

The verdict is held back until you have watched the run to its end, or skipped to its end. Then the page says **FAIL**, and why: the piece rose less than it had to, so it was not lifted. The three checks are listed with what was measured and what each is held against.

| Check | Passes when |
|---|---|
| Lifted | The piece rises to at least 80% of the height the recording lifts it to |
| Carried | From the first touch to the release the piece stays within 30 mm and 30 degrees of the recording |
| Placed | At the end the piece lies inside the circle, at rest |

The moment the run fails is marked on the track with a red tick. "Show that moment" stops the clock there.

## Step 2 · Try the other grip

After every result the page offers one next step, and the main button is that step. Here it is **Try another grip**.

The second grip is the same task from the same start, with one correction added to the joint targets. It passes. The page says **Better**, and then two sentences that matter more than the verdict: *one cell of the level passes. That is not the skill.*

Under the picture the page keeps a list of what changed. It now says **The hand moved**.

## Step 3 · Change only the standard

Now make the circle stricter. Nothing is simulated and nothing is asked of any server: the same recorded run is judged again from the numbers that were measured in it. The hand, the piece and the clock stay where they are.

At 10 mm the same run fails. The page says **Only the standard changed. The hand did not move.** The verdict of the level, with its own 40 mm circle, stays on the page beside yours.

This is the distinction the whole project is built on. A result can change because the motion changed, or because the rule changed. The page never lets one pass for the other.

## Step 4 · Compare, and hand it on

"Compare both grips" puts the two runs side by side: for each check, what each grip measured and what it is held against. The picture draws the piece under the other grip as an outline at the same moment of the same clock.

![Both grips side by side with what each one measured, the outline of the piece under the other grip in the picture, and the link to hand on](/docs/readme/try-compare.jpg)

"Copy challenge link" makes an address that holds the cell, the grip and the circle. Whoever opens it sees the same run under the same circle, with a line that says it was sent. What they change is their own: the link you sent is never changed by anyone who opens it.

## What you should have seen

- A verdict that waits until the run was watched.
- A failure that names the check, the measured number and the moment.
- A change of grip called "the hand moved", and a change of circle called "only the standard changed".
- The words `RECORDED SIMULATION` on the picture the whole time.

## What this showed, and what it did not

It showed two recorded rollouts of one cell of one level, judged honestly. It did not run a simulation: on the public copy nothing is computed, and the page says so. One cell that passes is not a skill yet, and measuring on a real hand is the step that follows.

On the local app with `numpy` and `mujoco`, the same screen can run the grip again on your machine and say whether every number matches the recording. The next tutorial does that from the command line: [Score a policy of your own](first-policy.md).

More about this screen: [Surfaces](../modules/first-screen.md).
