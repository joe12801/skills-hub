# -*- coding: utf-8 -*-
"""Offline signer resource locator (bundled SO libraries + minimal APK).

Priority:
  1. KS_SO_DIR / KS_APK_PATH environment variables (explicit override)
  2. Bundled scripts/sos/ next to this file
"""
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def so_dir():
    env_dir = os.environ.get('KS_SO_DIR')
    if env_dir and os.path.isdir(env_dir):
        return env_dir
    local = os.path.join(SCRIPT_DIR, 'sos')
    return local


def so_path(name):
    return os.path.join(so_dir(), name)


def mini_apk_path():
    env_apk = os.environ.get('KS_APK_PATH')
    if env_apk and os.path.isfile(env_apk):
        return env_apk
    cand = os.path.join(so_dir(), 'nebula_mini.apk')
    if os.path.isfile(cand):
        return cand
    return os.path.join(SCRIPT_DIR, 'sos', 'nebula_mini.apk')
