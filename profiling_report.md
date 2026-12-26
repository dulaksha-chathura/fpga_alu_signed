# Signed FPGA ALU & 7x7 Matrix Accelerator — Hardware Profiling Report

**Not measured yet.** Compile the branches (`python tools/build_10_branches.py`), then run
`python host/profile_select.py` with the board connected. It overwrites this file.

| Unit | Cycles (expected from the RTL state machines) |
| :--- | :--- |
| mul-shiftadd | 10/18/34/66/130 |
| mul-booth4 | 6/10/18/34/66 |
| mul-csa16 | 3/3/4/6/10 |
| div-restoring | 10/18/34/66/130 |
| div-nonrest | 11/19/35/67/131 |
| div-radix4 | 6/10/18/34/66 |
| mm-serial (3x3/5x5/7x7) | 29/127/345 |
| mm-vector | 12/28/52 |
| mm-rowpar | 6/8/10 |
