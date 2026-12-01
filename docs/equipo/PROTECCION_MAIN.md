# Protección de `main` y flujo por pull request

Brecha 9 de la Actividad 2: los cambios entraban directo a `main` desde una sola cuenta. El flujo acordado es:

1. **Una cuenta de GitHub por integrante**, invitada al repositorio `RBLInacap/LaSerenaSGR-` con permiso *Write*.
2. **Una rama por historia de usuario**: `feature/SGR-<n>-descripcion` (o `fix/`, `hotfix/`, `docs/`).
3. **Clave de Jira en cada commit**: `SGR-<n> Agrega …`. Jira enlaza el commit con la historia.
4. **Pull request hacia `main`** con la plantilla `.github/pull_request_template.md`.
5. **Revisión de otro integrante** (no del autor) y **CI en verde** antes del merge.
6. **`main` protegida**: nadie puede subir directo, ni siquiera el administrador.

El CI (`.github/workflows/ci.yml`) revisa en cada pull request el nombre de la rama y que cada commit mencione la clave `SGR`, además de las pruebas, la cobertura, `pip-audit`, `bandit` y `check --deploy`.

## Activar la protección (una vez, por un administrador del repositorio)

### Opción A: desde la web

*Settings → Branches → Add branch ruleset* (o *Add rule*) para `main`:

- [x] Require a pull request before merging
  - Required approvals: **1**
  - [x] Dismiss stale pull request approvals when new commits are pushed
  - [x] Require approval of the most recent reviewable push (quien sube el último cambio no puede aprobarlo)
- [x] Require status checks to pass: **convenciones**, **calidad-y-seguridad (3.11)**, **calidad-y-seguridad (3.12)**, **interfaz**
  - [x] Require branches to be up to date before merging
- [x] Require conversation resolution before merging
- [x] Do not allow bypassing the above settings (incluye administradores)
- [ ] Allow force pushes / Allow deletions: **desactivados**

### Opción B: con GitHub CLI

```bash
gh api -X PUT repos/RBLInacap/LaSerenaSGR-/branches/main/protection \
  -H "Accept: application/vnd.github+json" \
  --input - <<'EOF'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["convenciones", "calidad-y-seguridad (3.11)", "calidad-y-seguridad (3.12)", "interfaz"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews": true,
    "require_last_push_approval": true
  },
  "restrictions": null,
  "required_conversation_resolution": true,
  "allow_force_pushes": false,
  "allow_deletions": false
}
EOF
```

> En repositorios personales gratuitos y privados, GitHub no aplica la protección de ramas. Si aparece ese aviso, el repositorio debe ser público o pertenecer a una organización (GitHub Education da el plan necesario).

## Comprobar que quedó activa

```bash
git push origin main          # debe rechazarse: "protected branch hook declined"
gh api repos/RBLInacap/LaSerenaSGR-/branches/main/protection --jq '.required_pull_request_reviews'
```
