import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


RUN_COUNT = 100
TARGET_MHZ = 145.0
TARGET_CLOCK = re.compile(r"Max frequency for clock\s+'\$glbnet\$clk_133':\s+([0-9.]+) MHz")
SOURCE_PATTERNS = (
    "Makefile", "makehex.py", "hdl/*.v", "hdl/sd/*.v", "hdl/*.lpf",
    "fatfs/*.c", "fatfs/*.h",
    "picorv_*/*.c", "picorv_*/*.h", "picorv_*/*.S", "picorv_*/*.lds",
    "picorv_*/wasca-fallback.ss",
)


def run_make(make, targets, folder, env, log_mode="w"):
    with (folder / "log.txt").open(log_mode) as log:
        return subprocess.run(
            [make, *targets], cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT
        ).returncode


def packaging_environment(project, env):
    packer = shutil.which("ecppack", path=env.get("PATH"))
    if not packer and os.name == "nt":
        installed_suite = project.parent.parent.parent / "oss-cad-suite_new"
        suite = Path(env.get("YOSYSHQ_ROOT") or installed_suite)
        candidate = suite / "bin" / "ecppack.exe"
        if candidate.is_file():
            packer = str(candidate)
    if not packer:
        return None

    suite = Path(packer).resolve().parent.parent
    database = suite / "share" / "trellis" / "database"
    if os.name == "nt" and database.is_dir() and (suite / "lib").is_dir():
        env = env.copy()
        env["PATH"] = os.pathsep.join(
            (str(suite / "bin"), str(suite / "lib"), env.get("PATH", ""))
        )
        if not env.get("ECPPACK_FLAGS"):
            env["ECPPACK_FLAGS"] = f'--verbose --db "{database.as_posix()}"'
    return env


def sweep(run_count=RUN_COUNT):
    env = os.environ.copy()
    make_name = env.get("WASCA_MAKE") or "make"
    if os.name == "nt" and not env.get("WASCA_MAKE"):
        env["PATH"] = r"C:\msys64\ucrt64\bin;C:\msys64\usr\bin;" + env.get("PATH", "")
    make = shutil.which(make_name, path=env.get("PATH"))
    if make is None:
        print(f"GNU Make executable not found: {make_name}")
        return 1
    make = str(Path(make).resolve())

    project = Path(__file__).resolve().parent
    pack_env = packaging_environment(project, env)
    if pack_env is None:
        print("ecppack not found. Add Project Trellis or OSS CAD Suite to PATH.")
        return 1

    sweep_folder = Path(tempfile.mkdtemp(prefix="seed_sweep_", dir=project))
    print("Build output:", sweep_folder)

    report_path = sweep_folder / "report.csv"
    with report_path.open("w", newline="") as report:
        csv.writer(report).writerow(["run", "seed", "clk_133_mhz"])

    shared = sweep_folder / "shared"
    for pattern in SOURCE_PATTERNS:
        for source in project.glob(pattern):
            destination = shared / source.relative_to(project)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)

    print("Building shared firmware and Yosys netlist")
    if run_make(make, ["wasca.rv", "attosoc.json"], shared, env):
        print("Shared build failed. See", shared / "log.txt")
        return 1

    failed_runs = 0
    for run in range(1, run_count + 1):
        seed = run * 12345678
        print("SEED =", seed)
        folder = sweep_folder / f"temp_seed_{seed}"
        folder.mkdir()
        targets = [
            "-f", "../shared/Makefile",
            "PNR_NETLIST=../shared/attosoc.json",
            "PNR_LPF=../shared/hdl/wasca.lpf",
            f"SEED={seed}",
            "attosoc_out.config",
        ]
        status = run_make(make, targets, folder, env)

        frequency_mhz = None
        with (folder / "log.txt").open(errors="replace") as log:
            for line in log:
                if "Max frequency for clock" in line:
                    print(line.strip())
                    match = TARGET_CLOCK.search(line)
                    if match:
                        # The final report supersedes earlier placement estimates.
                        frequency_mhz = float(match.group(1))

        routed = (folder / "attosoc_out.config").is_file()
        timing = f"{frequency_mhz:.2f}" if routed and frequency_mhz is not None else ""
        with report_path.open("a", newline="") as report:
            csv.writer(report).writerow([run, seed, timing])

        packed = False
        if status == 0 and routed:
            pack_status = run_make(
                make, ["-f", "../shared/Makefile", "-o", "attosoc_out.config", "attosoc.bit"],
                folder, pack_env, log_mode="a",
            )
            packed = pack_status == 0 and all(
                (folder / artifact).is_file() and (folder / artifact).stat().st_size > 0
                for artifact in ("attosoc.bit", "attosoc.svf")
            )
        if not packed:
            failed_runs += 1
            print("Build failed. See", folder / "log.txt")

        if packed and frequency_mhz is not None and frequency_mhz >= TARGET_MHZ:
            print(f"Seed {seed} reached {frequency_mhz:.2f} MHz. Ending sweep.")
            break

    print(f"{run - failed_runs}/{run} builds produced a bitstream.")
    return int(failed_runs == run)


if __name__ == "__main__":
    raise SystemExit(sweep())
