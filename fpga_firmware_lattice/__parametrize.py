import csv
import shutil
import glob
import os
import re
import subprocess
import tempfile


RUN_COUNT = 100
TARGET_MHZ = 145.0
TARGET_CLOCK = re.compile(r"Max frequency for clock\s+'\$glbnet\$clk_133':\s+([0-9.]+) MHz")
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sweep_folder = tempfile.mkdtemp(prefix='seed_sweep_', dir='.')
print('Build output:', sweep_folder)
make = os.environ.get('WASCA_MAKE')
build_command = [make, 'bootstrap.hex', 'wasca.rv', 'attosoc.bit'] if make else [
    'cmd.exe', '/d', '/c', '__build.cmd'
]

report_path = os.path.join(sweep_folder, 'report.csv')
with open(report_path, 'w', newline='') as report:
    csv.writer(report).writerow(['run', 'seed', 'clk_133_mhz'])

shared_build_folder = None
shared_artifacts = ('bootstrap.hex', 'wasca.rv', 'attosoc.json')
failed_runs = 0
for i in range(1, RUN_COUNT + 1):
    seed = i*12345678
    print ("SEED = ",str(seed))
    tmp_folder = os.path.join(sweep_folder, 'temp_seed_' + str(seed))
    #create folder and subfolders
    os.makedirs(tmp_folder, exist_ok=True)
    os.makedirs(tmp_folder + '/picorv_bootstrap', exist_ok=True)
    os.makedirs(tmp_folder + '/picorv_firmware', exist_ok=True)
    os.makedirs(tmp_folder + '/fatfs', exist_ok=True)
    os.makedirs(tmp_folder+ '/hdl', exist_ok=True)
    os.makedirs(tmp_folder+ '/hdl/sd', exist_ok=True)
    #copy verilog files
    for file_path in glob.glob(os.path.join('./hdl/', '*.v')):
        shutil.copy(file_path, tmp_folder+'/hdl/')
    for file_path in glob.glob(os.path.join('./hdl/sd/', '*.v')):
        shutil.copy(file_path, tmp_folder+'/hdl/sd/')
    for file_path in glob.glob(os.path.join('./hdl/', '*.lpf')):
        shutil.copy(file_path, tmp_folder+'/hdl/')
    #copy c/h sources
    for file_path in glob.glob(os.path.join('./picorv_bootstrap/', '*.c')):
        shutil.copy(file_path, tmp_folder+'/picorv_bootstrap/')
    for file_path in glob.glob(os.path.join('./picorv_firmware/', '*.c')):
        shutil.copy(file_path, tmp_folder+'/picorv_firmware/')
    for file_path in glob.glob(os.path.join('./fatfs/', '*.c')):
        shutil.copy(file_path, tmp_folder+'/fatfs/')
    for file_path in glob.glob(os.path.join('./picorv_bootstrap/', '*.h')):
        shutil.copy(file_path, tmp_folder+'/picorv_bootstrap/')
    for file_path in glob.glob(os.path.join('./picorv_firmware/', '*.h')):
        shutil.copy(file_path, tmp_folder+'/picorv_firmware/')
    for file_path in glob.glob(os.path.join('./fatfs/', '*.h')):
        shutil.copy(file_path, tmp_folder+'/fatfs/')
    for file_path in glob.glob(os.path.join('./picorv_bootstrap/', '*.lds')):
        shutil.copy(file_path, tmp_folder+'/picorv_bootstrap/')
    for file_path in glob.glob(os.path.join('./picorv_firmware/', '*.lds')):
        shutil.copy(file_path, tmp_folder+'/picorv_firmware/')
    for file_path in glob.glob(os.path.join('./picorv_bootstrap/', '*.S')):
        shutil.copy(file_path, tmp_folder+'/picorv_bootstrap/')
    for file_path in glob.glob(os.path.join('./picorv_firmware/', '*.S')):
        shutil.copy(file_path, tmp_folder+'/picorv_firmware/')
    #copy build scripts
    for file_path in glob.glob(os.path.join('./', '__build.cmd')):
        shutil.copy(file_path, tmp_folder)
    for file_path in glob.glob(os.path.join('./', '__build2.cmd')):
        shutil.copy(file_path, tmp_folder)
    for file_path in glob.glob(os.path.join('./', '__run.cmd')):
        shutil.copy(file_path, tmp_folder)
    for file_path in glob.glob(os.path.join('./', 'Makefile')):
        shutil.copy(file_path, tmp_folder)
    for file_path in glob.glob(os.path.join('./', 'makehex.py')):
        shutil.copy(file_path, tmp_folder)
    #copy binaries
    for file_path in glob.glob(os.path.join('./picorv_bootstrap/', 'wasca-fallback.ss')):
        shutil.copy(file_path, tmp_folder+'/picorv_bootstrap/')
    for file_path in glob.glob(os.path.join('./picorv_firmware/', 'wasca-fallback.ss')):
        shutil.copy(file_path, tmp_folder+'/picorv_firmware/')
    #replace seed
    with open(tmp_folder+'/Makefile', 'r') as mf:
        mf_data = mf.read()
    new_mf_data = mf_data.replace('--seed 0', '--seed '+str(seed))
    with open(tmp_folder+'/Makefile', 'w') as mf:
        mf.write(new_mf_data)
    command = build_command
    if shared_build_folder is not None:
        for artifact in shared_artifacts:
            shutil.copy(os.path.join(shared_build_folder, artifact), tmp_folder)
        command = [make, '-o', 'attosoc.json', 'attosoc.bit']

    #launch the build
    with open(tmp_folder+'/log.txt', 'w') as f:
        build = subprocess.run(command, stdout=f, stderr=f, text=True, cwd=tmp_folder)
    build_succeeded = build.returncode == 0 and os.path.isfile(
        os.path.join(tmp_folder, 'attosoc.bit')
    )
    if not build_succeeded:
        failed_runs += 1
        print('Build failed. See', os.path.join(tmp_folder, 'log.txt'))

    frequency_mhz = None
    with open(tmp_folder+'/log.txt', 'r') as log:
        for line in log:
            if 'Max frequency for clock' in line:
                print(line.strip())
                match = TARGET_CLOCK.search(line)
                if match:
                    # The final report supersedes earlier placement estimates.
                    frequency_mhz = float(match.group(1))

    routed_config = os.path.join(tmp_folder, 'attosoc_out.config')
    routed = os.path.isfile(routed_config)
    with open(report_path, 'a', newline='') as report:
        csv.writer(report).writerow([i, seed, f'{frequency_mhz:.2f}' if routed and frequency_mhz is not None else ''])

    if make and shared_build_folder is None and routed and all(
        os.path.isfile(os.path.join(tmp_folder, artifact)) for artifact in shared_artifacts
    ):
        shared_build_folder = tmp_folder

    if routed and frequency_mhz is not None and frequency_mhz >= TARGET_MHZ:
        print(f'Seed {seed} reached {frequency_mhz:.2f} MHz. Ending sweep.')
        break

print(f'{i - failed_runs}/{i} builds produced a bitstream.')
if failed_runs:
    raise SystemExit(1)
