"""
Run the real ESA APEx "Ship Detection (S1/S2 Fusion)" service on Copernicus Data Space
(openEO) for Dublin Bay and download the result.

Login: the script prints a link. Open it and log in to Copernicus Data Space yourself.
No password is stored; the login token is not saved to disk.

Usage:  python -m validation.run_apex [start_date end_date]
        python -m validation.run_apex --job j-XXXX        (attach to an already submitted job)
"""

import os
import sys

import openeo

BACKEND = "https://openeo.dataspace.copernicus.eu"
PROCESS_URL = ("https://raw.githubusercontent.com/ESA-APEx/apex_algorithms/"
               "469727a7ddd98c74a0d61e8966b55bbd2f6630ad/algorithm_catalog/"
               "developmentseed/ship_detection/openeo_udp/ship_detection.json")
BBOX = {"west": -6.25, "south": 53.20, "east": -5.80, "north": 53.45}


def main():
    job_id = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--job" else None
    if job_id is None and len(sys.argv) == 3:
        start, end = sys.argv[1], sys.argv[2]
    else:
        start, end = "2026-11-11", "2026-11-13"
    out_dir = f"output/apex_{start}"
    os.makedirs(out_dir, exist_ok=True)

    print(f"Connecting to {BACKEND} ...", flush=True)
    conn = openeo.connect(BACKEND).authenticate_oidc(
        store_refresh_token=False,
        max_poll_time=1200,
        display=lambda msg: print(f"LOGIN: {msg}", flush=True),
    )
    print("LOGGED_IN", flush=True)

    if job_id:
        job = conn.job(job_id)
        print(f"JOB_ID {job.job_id} (attached, status {job.status()})", flush=True)
        if job.status() not in ("finished", "error", "canceled"):
            import time
            while job.status() not in ("finished", "error", "canceled"):
                print(f"STATUS {job.status()}", flush=True)
                time.sleep(20)
        if job.status() != "finished":
            print(f"JOB_FAILED status={job.status()}", flush=True)
            for entry in job.logs(level="error")[:20]:
                print(f"JOB_LOG {entry.get('message')}", flush=True)
            sys.exit(1)
    else:
        cube = conn.datacube_from_process(
            process_id="ship_detection",
            namespace=PROCESS_URL,
            bounding_box=BBOX,
            time=[start, end],
        )
        job = cube.create_job(title=f"APEx ship detection - Dublin Bay {start}..{end}")
        print(f"JOB_ID {job.job_id}", flush=True)
        job.start_and_wait(print=lambda m: print(f"STATUS {m}", flush=True))
    paths = job.get_results().download_files(out_dir)
    for p in paths:
        print(f"DOWNLOADED {p}", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
