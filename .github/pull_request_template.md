## Historia de usuario (Jira)

SGR-<n>: <título de la historia>

## Qué cambia

-

## Cómo se probó

- [ ] `python manage.py test sgr_app` pasa en local
- [ ] Si cambian modelos: `python manage.py makemigrations --check --dry-run` no detecta cambios pendientes
- [ ] Si hay migración con datos: se probó hacia adelante y hacia atrás sobre una copia de la base

## Revisión (la completa otro integrante)

- [ ] Ningún dato se borra físicamente (PROTECT, anulación o desactivación con auditoría)
- [ ] Los permisos y el ámbito (delegación, registros propios) se validan en el servidor
- [ ] No hay contraseñas, claves ni datos personales reales en el código ni en los commits
- [ ] El CI terminó en verde
