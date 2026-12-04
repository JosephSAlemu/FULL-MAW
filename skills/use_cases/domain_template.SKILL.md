---
name: use_cases/<folder_name>/domain
description: >
  Overview of the entire workflow
---

# <folder_name> — Domain Skill

# Tools

Context on any external non-python tools:
- External tool? Not built with python?

List modules to load to use the tool if necessary

---

# <Step_1> Inputs
Paths of the input files
Context of any specific information like a variable that controls thread count in the input files.

---

# <Step_1> Output & <Step_2> input
The outputs of the simulation and the description of the files. Then, how they feed into visualization.

^ You can have any number of steps that feed into each other for your workflow

---

# <Step_N> Output
Output files of the last step and what they are.

^ Step N stands for the last step in your workflow.

---
# Keep every section independent of the run's scale

^ This applies to every section above and below, and to every later edit of this
file, whether a person or an agent makes it.

The goal defines the scale of a run: how big the simulation is, how many ranks and
threads it gets, how many instances run at once. The skill file defines the workflow,
which does not change when those numbers do. A skill file that has a run's size
written into it produces good results at that one size and quietly worse results at
every other.

So write each section specific enough to run the workflow correctly, and general
enough to stay correct when the run grows or shrinks:

- Name the input file that holds a setting, not the value you last saw in it. The
  value is read at run time; a number copied into the skill goes stale the first time
  someone edits the input.
- Where an output depends on the size of the run -- an image resolution, a grid, a
  bin count, a chunk size -- give the relationship it follows, not the number it came
  out to. State what it is derived from, so it is recomputed for each run instead of
  being inherited from the run that happened to be current when this was written.
- Say "per instance" or "per simulation" wherever a step may run more than once
  concurrently, so nothing reads as a single global thing.
- Never write a rank count, thread count, instance count, file size, step number or
  particle count as a fixed fact of the workflow. Those come from the goal and from
  the input files.

---
## Common Pitfalls

| Pitfall | Solution |
|---|---|


^ Here you can add pitfalls and solutions if an agent makes an error or have the explorer automatically do it.

---

## Guidelines (optional)
Bullet points of restrictions for the explorer agent running the simulation.