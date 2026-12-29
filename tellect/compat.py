"""Django 4.2 on Python 3.14.

`copy(super())` no longer works on Python 3.14, and Django 4.2 uses it to copy
template contexts, so every admin page fails with "'super' object has no
attribute 'dicts'". Django 5.2 has the real fix. Delete this file, and its call
in tellect/__init__.py, after upgrading.
"""
import sys

import django


def patch_template_context_copy():
    if sys.version_info < (3, 14) or django.VERSION >= (5, 2):
        return
    from django.template.context import BaseContext

    def __copy__(self):
        duplicate = BaseContext()
        duplicate.__class__ = self.__class__
        duplicate.__dict__ = self.__dict__.copy()
        duplicate.dicts = self.dicts[:]
        return duplicate

    BaseContext.__copy__ = __copy__
