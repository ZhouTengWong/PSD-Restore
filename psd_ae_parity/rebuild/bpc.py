"""Verify both AE readbacks before publishing an AEP."""
def verify_depth(report, lines):
    readings = [line.partition(" | ")[2] for line in lines if " | BPC " in line]
    if readings != ["BPC actual=16", "BPC before_save=16"]:
        return False
    report["project_bpc"] = int(readings[-1].split("=")[1])
    return True
