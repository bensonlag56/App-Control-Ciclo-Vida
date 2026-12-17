"""Pruebas unitarias por módulo.

La base de datos se fija aquí porque este archivo se carga antes que la aplicación: así nunca se
usa la del archivo .env (Neon), aunque tenga definida TEST_DATABASE_URL.
"""
import os

os.environ['TEST_DATABASE_URL'] = 'sqlite://'
