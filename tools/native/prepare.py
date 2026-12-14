"""One-time, opt-in installation of the pinned runtime. Never run on normal launch."""

import ctypes
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import sysconfig
import venv
from pathlib import Path

WHEEL = "project_auditor-3.0.5-py3-none-any.whl"
SHA256 = "90e51932a7fa741d7de14fc3ba4da7de0437ba41b6c533848f55061e687c8345"
# Binary wheels only. Fail closed if a platform needs additional packages.
RUNTIME = (
    "PySide6==6.12.1",
    "PySide6_Addons==6.12.1",
    "PySide6_Essentials==6.12.1",
    "PySide6_Pdf==6.12.1.140",
    "PySide6_WebEngine==6.12.1.140",
    "shiboken6==6.12.1",
    "cryptography==51.0.1",
    "cffi==2.1.1",
    "pycparser==3.12",
    "defusedxml==0.7.1",
    "openpyxl==3.1.5",
    "et_xmlfile==2.0.0",
    "pypdf==7.3.1",
    "python-docx==1.2.0",
    "lxml==6.2.1",
    "pydantic==2.14.4",
    "pydantic_core==2.50.5",
    "annotated-types==0.8.0",
    "typing-inspection==0.4.5",
    "typing_extensions==4.16.0",
)


# SHA-256 of compatible non-yanked PyPI binary wheels for Windows x64 and
# macOS 14+ arm64, CPython 3.12–3.14. Source: pypi.org/pypi/<name>/<version>/json.
HASHES = {
    "PySide6==6.12.1": (
        # pyside6-6.12.1-cp310-abi3-macosx_14_0_universal2.whl
        "19ece99d33e4094434288013abaaa6ddd64ee1ad26eea30b5ee095e86086228c",
        # pyside6-6.12.1-cp310-abi3-win_amd64.whl
        "16e83d63c1d859e028c0073459119afeed041fd37d6d3bd04915460e1bdfedc6",
    ),
    "PySide6_Addons==6.12.1": (
        # pyside6_addons-6.12.1-cp310-abi3-macosx_14_0_universal2.whl
        "347dced5ab927f49c2411570d05e96beb0b6f1a8877dc0e2e1f304169a70ef75",
        # pyside6_addons-6.12.1-cp310-abi3-win_amd64.whl
        "14c5264550e47d0a0647cee989bb1568021c37c8cec976c39a492a14e9ca2bb7",
    ),
    "PySide6_Essentials==6.12.1": (
        # pyside6_essentials-6.12.1-cp310-abi3-macosx_14_0_universal2.whl
        "57145211a3d42fef0e03053e2e95558e9f46e719a7144533b04d50820666c66c",
        # pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl
        "b5b31abbf2d5c64e8b756d81b198744ef62b0a3c47f0e33ca87523fdd369a9ea",
    ),
    "PySide6_Pdf==6.12.1.140": (
        # pyside6_pdf-6.12.1.140-cp310-abi3-macosx_14_0_universal2.whl
        "14f3b9a39dcc99a46915eb49d145d134b056700031604c52af67e1a0f0a7ff37",
        # pyside6_pdf-6.12.1.140-cp310-abi3-win_amd64.whl
        "e52e2bdac52639e09ad5067ef7b1e91f3a1dc992107658e1f500ff2b35bd4f75",
    ),
    "PySide6_WebEngine==6.12.1.140": (
        # pyside6_webengine-6.12.1.140-cp310-abi3-macosx_14_0_universal2.whl
        "6489c00197a56cac45544c4cb42c0ccc6acf5b9fc3aa10522b37e4d78c0635ca",
        # pyside6_webengine-6.12.1.140-cp310-abi3-win_amd64.whl
        "53e48784eb270d75e2f6551bcb7285a9774f2a645c75d9be1f001d45caea65b6",
    ),
    "shiboken6==6.12.1": (
        # shiboken6-6.12.1-cp310-abi3-macosx_14_0_universal2.whl
        "65674daaf4722d392c7d01859bf26a38e878a7a7d9d49ae2a8eba49ff70df084",
        # shiboken6-6.12.1-cp310-abi3-win_amd64.whl
        "2f1946526681a6b18c5cb9bc3dd40c30d1eb1e074d5ae092ab05ecdd9b50b8ff",
    ),
    "cryptography==51.0.1": (
        # cryptography-51.0.1-cp311-abi3-macosx_11_0_arm64.whl
        "bd30acaa76c9f3a0037cb2a9250558bf207b98b9fc97dc1322654986f8a789c2",
        # cryptography-51.0.1-cp311-abi3-win_amd64.whl
        "4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854",
        # cryptography-51.0.1-cp39-abi3-macosx_11_0_arm64.whl
        "2dee44de9454b6530a36f2eb8cc4945c4240b9c5684f6196b19500c5ab647fff",
        # cryptography-51.0.1-cp39-abi3-win_amd64.whl
        "f2fba05f966c2b3e7f04b7978ffaf79c6c857d1535b8345968bd81958ff3f89b",
    ),
    "cffi==2.1.1": (
        # cffi-2.1.1-cp312-cp312-macosx_11_0_arm64.whl
        "f81b3b8f3d4e343550fa4baa0e479bba9f2d29ce9c2e9b51d1ce1718d7442fcf",
        # cffi-2.1.1-cp312-cp312-win_amd64.whl
        "f53e442b08449d42821fa4a4fba000095af9f62742a500f978a9f557ec44339a",
        # cffi-2.1.1-cp313-cp313-macosx_11_0_arm64.whl
        "19ee6127ee34de7d83ce3d371ebc5ed91addbdcc39f9ab15ce4eb35a4e534971",
        # cffi-2.1.1-cp313-cp313-win_amd64.whl
        "1aa5645c30469b09530c4ebca77ebf8f17618293c58f8549cb1a543a50236e7d",
        # cffi-2.1.1-cp314-cp314-macosx_11_0_arm64.whl
        "661c298b4821edebead0c91edd2b00374d67ad7c5a1f7a91d4442633b79d6a72",
        # cffi-2.1.1-cp314-cp314-win_amd64.whl
        "3222ba5d678f80a030e6afbcc33dc1ae5cb45facabb61cee2c7016b8432fde48",
    ),
    "pycparser==3.12": (
        # pycparser-3.12-py3-none-any.whl
        "a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e",
    ),
    "defusedxml==0.7.1": (
        # defusedxml-0.7.1-py2.py3-none-any.whl
        "a352e7e428770286cc899e2542b6cdaedb2b4953ff269a210103ec58f6198a61",
    ),
    "openpyxl==3.1.5": (
        # openpyxl-3.1.5-py2.py3-none-any.whl
        "5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2",
    ),
    "et_xmlfile==2.0.0": (
        # et_xmlfile-2.0.0-py3-none-any.whl
        "7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa",
    ),
    "pypdf==7.3.1": (
        # pypdf-7.3.1-py3-none-any.whl
        "2068a8b29c28e498eb1c1fe531c53ef8f9be323252cb42fb9b3d1d3190ea91c3",
    ),
    "python-docx==1.2.0": (
        # python_docx-1.2.0-py3-none-any.whl
        "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7",
    ),
    "lxml==6.2.1": (
        # lxml-6.2.1-cp312-cp312-macosx_10_13_universal2.whl
        "55b9e8ce2531603df4e7e82b2b9a8a9bbd76280cc690e305833e639e0824d85e",
        # lxml-6.2.1-cp312-cp312-win_amd64.whl
        "104de12ae0c6fae326225dd5f4b04e73226378acab0e4656b151515a7ab8fff7",
        # lxml-6.2.1-cp313-cp313-macosx_10_13_universal2.whl
        "759d057e3e59f5aace82069c7855016f5a0cb86e2fef517db1e64492efcd4bed",
        # lxml-6.2.1-cp313-cp313-win_amd64.whl
        "312dcab1b25318de631490c7ba849bf4fcaa93715a3f79ac1ef05c4f2835a368",
        # lxml-6.2.1-cp314-cp314-macosx_10_15_universal2.whl
        "5358dd5661a33aaf60022f2a2367d9296a788f3f2e2560dbcdbefb6d88fefbd3",
        # lxml-6.2.1-cp314-cp314-win_amd64.whl
        "4507e3c6e0586c7d26aae76afe0c397a438f428ec8b9924ed60b2a482b6c24c7",
    ),
    "pydantic==2.14.4": (
        # pydantic-2.14.4-py3-none-any.whl
        "653a2ad9f6d8858529c77c72717d0ea991d6c6837fe683246b2f4b2bbfc3fadc",
    ),
    "pydantic_core==2.50.5": (
        # pydantic_core-2.50.5-cp312-cp312-macosx_11_0_arm64.whl
        "a9bcf23628860d5a90cacdc188ee3b7d0547a38eb985214f03e7002a6ca0e558",
        # pydantic_core-2.50.5-cp312-cp312-win_amd64.whl
        "baa107902f8e38011a5f79836d905eb6bfaac1d4b0bd09fc86509b711d0b09c8",
        # pydantic_core-2.50.5-cp313-cp313-macosx_11_0_arm64.whl
        "639a51931869c0594d8723b2f529c547db1aa33dc9571d001dc205d896170c08",
        # pydantic_core-2.50.5-cp313-cp313-win_amd64.whl
        "d34c0d4dd4a318f2be788a60a972c3a1ed5da0155a7c06d6dd810dc5d60ad704",
        # pydantic_core-2.50.5-cp314-cp314-macosx_11_0_arm64.whl
        "e8fe516a4b3b06e4ff83b9adee4a786d28a617e5fb5fe90bda49fb6f52a5ac19",
        # pydantic_core-2.50.5-cp314-cp314-win_amd64.whl
        "887424ba7c2145e97f131bc2cc73383a8c464d7bcd56eb98bbd941afb6868b95",
    ),
    "annotated-types==0.8.0": (
        # annotated_types-0.8.0-py3-none-any.whl
        "f072f4d804ea359e4eaf198b1af7a8b0943881a87f31bb764f8bf219bb9419e0",
    ),
    "typing-inspection==0.4.5": (
        # typing_inspection-0.4.5-py3-none-any.whl
        "bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39",
    ),
    "typing_extensions==4.16.0": (
        # typing_extensions-4.16.0-py3-none-any.whl
        "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
    ),
}


def locked_requirements(wheel: Path):
    lines = []
    for pin in RUNTIME:
        hashes = " ".join("--hash=sha256:" + digest for digest in HASHES[pin])
        lines.append(f"{pin} {hashes}")
    lines.append(wheel.resolve().as_uri() + " --hash=sha256:" + SHA256)
    return "\n".join(lines) + "\n"


def safe_interpreter():
    if sys.implementation.name != "cpython" or sys.version_info[:2] not in {
        (3, 12),
        (3, 13),
        (3, 14),
    }:
        return False
    if sysconfig.get_config_var("Py_GIL_DISABLED"):
        return False
    if struct.calcsize("P") != 8 or not sys.flags.isolated or not sys.flags.no_site:
        return False
    if sys.platform == "win32":
        return (
            sysconfig.get_platform() == "win-amd64"
            and not ctypes.windll.shell32.IsUserAnAdmin()
        )
    return (
        sys.platform == "darwin" and os.uname().machine == "arm64" and os.geteuid() != 0
    )


def pip_environment():
    # Ignore ambient indexes, user credentials, .netrc, proxies and Python/Qt hooks.
    keep = {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "LANG",
        "LC_CTYPE",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(PIP_CONFIG_FILE=os.devnull, NETRC=os.devnull, PATH=os.defpath)
    return env


def provision(target: Path, wheel: Path):
    if (
        not target.is_absolute()
        or target.name != "3.0.5"
        or target.parent.name != "Runtime"
    ):
        return 2
    if wheel.is_symlink() or hashlib.sha256(wheel.read_bytes()).hexdigest() != SHA256:
        return 3
    # A new directory is also the lock; never clear or replace an existing environment.
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    success = False
    try:
        venv.EnvBuilder(with_pip=True, symlinks=False).create(target)
        command = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        pip = [
            str(command),
            "-I",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "--no-input",
            "--no-cache-dir",
            "--keyring-provider",
            "disabled",
        ]
        lock = target / "runtime.lock"
        with lock.open("x", encoding="ascii", newline="\n") as output:
            output.write(locked_requirements(wheel))
        for options in (
            [
                "install",
                "--no-user",
                "--only-binary=:all:",
                "--no-deps",
                "--index-url",
                "https://pypi.org/simple",
                "--require-hashes",
                "-r",
                str(lock),
            ],
            ["check"],
        ):
            subprocess.run(
                [*pip, *options],
                cwd=target,
                env=pip_environment(),
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        lock.unlink()
        (target / "installed.sha256").write_text(SHA256, encoding="ascii")
        success = True
        return 0
    finally:
        if not success:
            # Only the fresh, private runtime created by this invocation.
            shutil.rmtree(target, ignore_errors=True)


def main(args):
    if len(args) != 2 or args[0] != "--install-from-pypi":
        return 2
    if not safe_interpreter():
        return 4
    try:
        print(
            "Installing Project Auditor in a personal environment. Please wait.",
            flush=True,
        )
        return provision(Path(args[1]), Path(__file__).with_name(WHEEL))
    except FileExistsError:
        return 5
    except (OSError, ValueError, subprocess.SubprocessError):
        return 6


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
