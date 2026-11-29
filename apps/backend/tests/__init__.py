"""Test package of the workflow slice.

The package marker (``__init__.py``) keeps the module names of this suite
unique: the repository root already owns test modules called ``test_dag.py``
and ``test_scheduler.py`` (``tests/orchestrator/``), and pytest would refuse to
collect two modules with the same basename.
"""
