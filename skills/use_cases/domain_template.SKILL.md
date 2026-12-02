---
name: use_cases/<folder_name>/domain
description: >
  Reproduce a HACC cosmological N-body result: run the existing HACC simulation, then
  analyze its halo output and produce a dark-matter density-slice image. Applies
  whenever the work involves HACC, GenericIO snapshots, FOF/SOD halo catalogs, or "The
  Last Journey" sample run.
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
## Common Pitfalls

| Pitfall | Solution |
|---|---|


^ Here you can add pitfalls and solutions if an agent makes an error or have the explorer automatically do it.

---

## Guidelines (optional)
Bullet points of restrictions for the explorer agent running the simulation.