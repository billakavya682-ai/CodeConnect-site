"""Code execution for the classroom runner: Python, JavaScript, C and Java.

Programs run in an empty temporary directory with a minimal environment, a wall
clock timeout and (on Linux) resource limits. This is a classroom runner, not a
security sandbox: deploy it only where students are trusted, or behind an
isolated execution service.
"""
import os
import shutil
import subprocess
import sys
import tempfile

MAX_OUTPUT = 10000

LANGUAGES = {
    'python': {'label': 'Python 3', 'mode': 'python', 'file': 'main.py', 'comment': '#'},
    'javascript': {'label': 'JavaScript (Node.js)', 'mode': 'javascript', 'file': 'main.js', 'comment': '//'},
    'c': {'label': 'C (GCC)', 'mode': 'text/x-csrc', 'file': 'main.c', 'comment': '//'},
    'java': {'label': 'Java', 'mode': 'text/x-java', 'file': 'Main.java', 'comment': '//'},
}

TEMPLATES = {
    'python': 'name = input()\nprint("Hello,", name)\n',
    'javascript': ("const input = require('fs').readFileSync(0, 'utf8').trim();\n"
                   "console.log('Hello, ' + input);\n"),
    'c': ('#include <stdio.h>\n\nint main(void) {\n    char name[100];\n    scanf("%99s", name);\n'
          '    printf("Hello, %s\\n", name);\n    return 0;\n}\n'),
    'java': ('import java.util.*;\n\npublic class Main {\n    public static void main(String[] args) {\n'
             '        Scanner in = new Scanner(System.in);\n        String name = in.next();\n'
             '        System.out.println("Hello, " + name);\n    }\n}\n'),
}


def _tool(name):
    return shutil.which(name)


def available_languages():
    """Languages whose toolchain is installed on this server, in display order."""
    found = ['python']
    if _tool('node'):
        found.append('javascript')
    if _tool('gcc'):
        found.append('c')
    if _tool('javac') and _tool('java'):
        found.append('java')
    return found


def _limits(cpu, memory, nproc):
    """Return a preexec_fn that applies Linux resource limits to the child process."""
    if os.name != 'posix':
        return None

    def apply():
        import resource
        rules = [(resource.RLIMIT_CPU, cpu), (resource.RLIMIT_FSIZE, 1024 * 1024)]
        if memory:
            rules.append((resource.RLIMIT_AS, memory))
        if nproc:
            rules.append((resource.RLIMIT_NPROC, nproc))
        for res, value in rules:
            try:
                resource.setrlimit(res, (value, value))
            except (ValueError, OSError):
                pass
    return apply


def _env():
    env = {'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1', 'LANG': 'C.UTF-8'}
    for key in ('SYSTEMROOT', 'PATH', 'TEMP', 'TMP', 'JAVA_HOME', 'HOME'):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _clean(text, workdir):
    text = (text or '').replace(workdir + os.sep, '').replace(workdir, '')
    return text.replace('File "<string>", ', '')


def _exec(cmd, inp, workdir, timeout, preexec):
    return subprocess.run(cmd, input=inp, text=True, encoding='utf-8', errors='replace', capture_output=True,
                          timeout=timeout, cwd=workdir, env=_env(), preexec_fn=preexec)


def run(code, inp, language='python'):
    """Run a program and return (ok, stdout, error_text)."""
    if language not in LANGUAGES:
        return False, '', f'Unsupported language: {language}'
    if language not in available_languages():
        return False, '', f'{LANGUAGES[language]["label"]} is not installed on this server.'
    timeout = 8 if language == 'java' else 4
    try:
        with tempfile.TemporaryDirectory(prefix='cc_run_') as workdir:
            source = os.path.join(workdir, LANGUAGES[language]['file'])
            with open(source, 'w', encoding='utf-8') as fh:
                fh.write(code)
            if language == 'python':
                cmd = [sys.executable, '-I', source]
                preexec = _limits(4, 256 * 1024 * 1024, 64)
            elif language == 'javascript':
                # V8 reserves a large address space, so only CPU and heap limits are applied.
                cmd = [_tool('node'), '--max-old-space-size=128', source]
                preexec = _limits(4, None, None)
            elif language == 'c':
                binary = os.path.join(workdir, 'main.exe' if os.name == 'nt' else 'main')
                comp = _exec([_tool('gcc'), '-O2', '-std=c11', '-o', binary, source, '-lm'], '', workdir, 15, None)
                if comp.returncode != 0:
                    return False, '', 'Compilation error\n' + _clean(comp.stderr, workdir).strip()[-MAX_OUTPUT:]
                cmd = [binary]
                preexec = _limits(4, 256 * 1024 * 1024, 64)
            else:  # java
                comp = _exec([_tool('javac'), '-J-Xmx256m', source], '', workdir, 30, None)
                if comp.returncode != 0:
                    return False, '', 'Compilation error\n' + _clean(comp.stderr, workdir).strip()[-MAX_OUTPUT:]
                cmd = [_tool('java'), '-Xmx128m', '-Xss8m', '-XX:+UseSerialGC', '-cp', workdir, 'Main']
                preexec = _limits(8, None, None)
            p = _exec(cmd, inp, workdir, timeout, preexec)
            out, err = p.stdout.rstrip(), _clean(p.stderr, workdir).strip()
        if len(out) > MAX_OUTPUT:
            out = out[:MAX_OUTPUT] + '\n... output truncated ...'
        if p.returncode != 0 and not err:
            err = f'Program exited with code {p.returncode}.'
        return p.returncode == 0, out, err[-MAX_OUTPUT:]
    except subprocess.TimeoutExpired:
        return False, '', f'Time limit exceeded ({timeout} seconds). Check for an infinite loop or a missing input value.'
    except Exception as exc:  # noqa: BLE001 - report any runner failure to the user
        return False, '', str(exc)
