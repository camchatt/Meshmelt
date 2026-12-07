"""Build only application-owned modules into native Windows extensions."""
from pathlib import Path
from setuptools import setup, Extension
from Cython.Build import cythonize
from Cython.Compiler import Options
Options.docstrings = False
root = Path(__file__).resolve().parents[2]
paths = [p for package in ('converter_app', 'recovery') for p in (root/package).rglob('*.py') if p.name != '__init__.py' and not p.name.startswith('test_')]
extensions = [Extension('.'.join(p.relative_to(root).with_suffix('').parts), [str(p.relative_to(root))]) for p in paths]
setup(name='mesh-to-cad-private-runtime', ext_modules=cythonize(extensions, build_dir='build/cython', compiler_directives={'language_level':3,'annotation_typing':False,'infer_types':False,'embedsignature':False,'emit_code_comments':False}), script_args=['build_ext','--build-lib','build/native','--build-temp','build/objects'])
