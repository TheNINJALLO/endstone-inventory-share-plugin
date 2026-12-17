# Native inventory synchronization

The bridge calls `Mob::sendInventory(false)` through Endstone's native player inventory wrapper. It uses pinned Endstone v0.11.18 headers and pybind11's checked conduit to obtain the C++ inventory pointer. There are no hand-written object offsets, function addresses, synthetic stack IDs, or client transaction overrides. This release targets Endstone 0.11.18 and BDS 1.26.71.1.

The bridge uses the CPython 3.10 stable ABI (`Py_LIMITED_API=0x030A0000`) and runs on the server thread with the GIL retained. Python verifies the BDS executable SHA-256 and Endstone version before loading it. Unknown builds remain blocked before shared data is applied.

## Build

Install Python 3.11 development headers, Clang 20, Conan 2, CMake 3.29+, Ninja, C++23 support, and Python `build`. On Linux install matching libc++/libc++abi 20 development packages. On Windows use an x64 Visual Studio developer shell with clang-cl on PATH.

```sh
python -m pip install 'conan>=2,<3' 'cmake>=3.29,<4' ninja build
conan remote add endstone https://conan.cloudsmith.io/endstone/conan/ --force
python scripts/build_native.py --output scratch/native
```

Set `INVSHARE_NATIVE_LIBRARY` to `scratch/native/inventory_sync.so` (Linux) or `scratch/native/inventory_sync.dll` (Windows), then run `python -m build --wheel`. The build refuses to package a wheel without the helper. Linux release builds use Ubuntu 22.04 and static libc++; glibc 2.35+ is required. No BDS server files are included in the wheel.

`CMakeLists.txt` fetches Endstone commit `d90d27a2add4991c5fd24c6440bf80f3bedc92e5`. Two unsupported formatting expressions in `result.h` are replaced in a generated build-directory copy; the SDK checkout remains untouched, and layouts and inventory behavior are unchanged. `--sdk` may use an already checked-out copy of that same commit. Dependency versions are pinned in `conanfile.py`.

Bundled notices and licenses are in `src/endstone_inventory_share_plugin/_native/`. Before adding a new runtime profile, qualify the actual platform wheel with both live fixtures and update the validation record.

For 2.7.16, CI builds both platform wheels and requires the lifecycle/MariaDB suites on Python 3.11, 3.13 and 3.14. `scripts/test_native_runtime.py` checks each packaged bridge inside BDS 1.26.71.1 and records its wheel hash, exact runtime guard, invalid-object rejection and clean shutdown. These headless checks do not exercise player restore/refresh or connected-client equipment; those acceptance results must be recorded separately.
