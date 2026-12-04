---
name: use_cases/<folder_name>/domain
description: >
  Overview of the entire workflow
---

# <folder_name> — Domain Skill

^ Keep every section below independent of the run's scale. This applies to the whole
^ file and to every later edit of it, whether a person or an agent makes it.
^
^ The goal sets the scale of a run -- how big the simulation is, how many ranks and
^ threads it gets, how many instances run at once. The skill file describes the
^ workflow, which does not change when those numbers do. A skill file with a run's
^ size written into it gives good results at that one size and quietly worse results
^ at every other.
^
^ So write each section specific enough to run the workflow correctly, and general
^ enough to stay correct when the run grows or shrinks:
^   - Name the input file that holds a setting, not the value you last saw in it.
^   - Where an output depends on the size of the run (an image resolution, a grid, a
^     bin count, a chunk size), give the relationship it follows and what it is
^     derived from, not the number it came out to.
^   - Say "per instance" wherever a step may run more than once concurrently.
^   - Never write a rank count, thread count, instance count, step number, particle
^     count or file size as a fixed fact of the workflow. Those come from the goal
^     and from the input files.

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
## Common Pitfalls

| Pitfall | Solution |
|---|---|


^ Here you can add pitfalls and solutions if an agent makes an error or have the explorer automatically do it.

---

## Guidelines (optional)
Bullet points of restrictions for the explorer agent running the simulation.