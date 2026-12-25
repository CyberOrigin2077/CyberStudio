---
summary: Every module of the cyberstudio package, with its public functions and classes, read from the source.
note: {modules} modules, {functions} functions and classes
nav: Python package
kind: reference
source: CyberAgent/cyberstudio/__init__.py
---
# Python package

`cyberstudio` is one package on the Python standard library. The modules that simulate contact physics also need `numpy` and `mujoco`, and each page says so.

Most people use CyberStudio through the command line, the local app or the MCP tools, and those are the supported ways in. The functions below are what those three are built on. They are listed so that you can read the code with a map, and they may change between versions.

<!-- generate: python -->

## Reading a module page

- **Constants** are the values a module fixes, as they are in the source.
- **Functions** and **classes** are listed with their signature. The text under each is what the source says about it.
- A name that starts with an underscore is internal and is not listed.
- **Imports** names `numpy` or `mujoco` when the module imports it itself. A module that calls such a module needs what that one needs, and its description says so.
