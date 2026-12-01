# dev-flow

Plugin de Claude Code con nuestro flujo de trabajo de desarrollo: empezar una subtarea de Jira con su rama y su worktree, el resumen de la mañana, revisar y cerrar PRs, y rellenar los worklogs al final de la jornada.

Son skills de Claude, así que funcionan igual en macOS, Linux y Windows, y usan los conectores de Claude (Jira, Outlook, Teams) en lugar de tokens propios. Si usas [Herdr](https://herdr.dev), abren los espacios y las pestañas en él; si no, trabajan en la propia sesión de Claude.

## Rutinas

| Comando | Qué hace |
|---|---|
| `/dev-flow:new-subtask OEO-574` | Lee el ticket en Jira y crea su rama con el nombre que da Jira (sub-tarea → `feature/…`, desde la rama de su story; story → `story/…`, desde develop). Si la story aún no tiene rama, la crea en origin desde develop actualizado. Crea el worktree, instala dependencias y abre una sesión de Claude que planifica el ticket. Si Jira no está conectado, se para. |
| `/dev-flow:good-morning` | PRs que revisar, estado de las tuyas y novedades de las últimas 24 h en develop y tus stories |
| `/dev-flow:review-pr [n]` | Elige una PR (o la que le digas) y la revisa con `/pr-workflow:code-review` |
| `/dev-flow:close-pr [rama]` | Borra el worktree, el espacio de Herdr y la rama local de una PR mergeada |
| `/dev-flow:good-bye [días]` | Rellena los worklogs de Jira pendientes con lo que encuentra en git, GitHub, el calendario y Teams, y te da los fichajes para Factorial |
| `/dev-flow:my-stories` | Tus ramas story abiertas |

Todas menos `good-bye` se lanzan dentro del repo. Ninguna escribe en Jira, hace push ni borra nada sin enseñarte antes qué va a hacer y pedirte confirmación.

## Instalar

1. Instala [Claude Code](https://claude.com/claude-code), `git`, `gh` (con `gh auth login`) y Python 3.
2. Conecta en Claude los conectores que usan las rutinas (claude.ai → Settings → Connectors):
   - Atlassian, que necesitan `new-subtask` y `good-bye`.
   - Microsoft 365 (Outlook y Teams), para `good-bye`.
3. Clona el repo y ejecuta el instalador:

   ```sh
   git clone <url-de-este-repo> dev-flow
   python3 dev-flow/install.py          # en Windows: python dev-flow\install.py
   ```

   Instala el plugin y deja que Claude lea esta carpeta. Si usas varias cuentas de Claude, añade `--claude-dir <carpeta>` una vez por cuenta.

Para actualizar: `git pull` y vuelve a ejecutar `install.py`. Claude lee el plugin de esta carpeta, así que los cambios en las skills se ven en las sesiones nuevas.

## Configuración

Los valores del equipo están en [`config/defaults.json`](config/defaults.json):
- sitio y proyectos de Jira, y organización de GitHub;
- carpetas de repos;
- horario por día de la semana (de ahí salen las horas de la jornada);
- tickets de reuniones, formación y releases;
- comando de revisión.

Para cambiar algo solo para ti, crea `~/.config/dev-flow/config.json` con las claves que quieras sobrescribir. Por ejemplo, reglas propias para imputar horas:

```json
{
  "worklog": {
    "extra_rules": ["Pruebas y coordinación de ECI → OEO-17"]
  }
}
```

`python3 scripts/config.py` enseña la configuración final.

| Clave | Para qué |
|---|---|
| `jira.site`, `jira.projects` | Sitio de Jira y prefijos de tickets que se buscan en PRs y ramas |
| `github.owner` | Organización de GitHub en la que `good-bye` busca PRs, revisiones y commits |
| `repos` | Carpetas con tus repos, para `good-bye` |
| `worktrees` | Dónde crear los worktrees. Vacío: la carpeta de worktrees de Herdr, o `~/.herdr/worktrees` |
| `workday` | Tramos de cada día de la semana |
| `worklog` | Tickets para reuniones, admin, formación y releases, y `extra_rules` |
| `review_command` | Skill de revisión de PRs de `review-pr` |
| `timezone` | Zona horaria de los worklogs |

## Estructura

| Carpeta | Contenido |
|---|---|
| `skills/<rutina>/SKILL.md` | Cada rutina |
| `scripts/` | Auxiliares en Python que usan las skills: configuración, datos del repo, nombre de rama según Jira, tus stories y la actividad para los worklogs |
| `config/defaults.json` | Valores del equipo |
| `.claude-plugin/` | Manifiesto del plugin y del marketplace (este repo es las dos cosas) |
