"""
Checks of the ship detector against other methods. Run from the repository root:

    python -m validation.run_apex              real ESA APEx ship detection via openEO (needs a CDSE login)
    python -m validation.compare_apex          our detector vs our copy of the APEx rules
    python -m validation.compare_real_apex     our detector vs the real APEx output
    python -m validation.target_review         close-ups of radar targets grouped by AIS status

Extra packages: pip install -r validation/requirements.txt
"""
