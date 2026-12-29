import { Plugin } from "@opencode/plugin/tui"
import type { Context } from "@opencode/plugin/tui/context"
import { createResource, createSignal, onCleanup, Show } from "solid-js"
import { bridge, channels, type Row, type Status } from "./client.ts"
import { spawn } from "node:child_process"
import { homedir } from "node:os"
import { join } from "node:path"
import { existsSync } from "node:fs"

const panels = [
  ["Hermes · Gateway y canales", "hermes", "gateway", "setup"],
  ["Hermes · Panel web", "hermes", "webapp"],
  ["Hermes · Modelos y proveedores", "hermes", "model"],
  ["Hermes · Herramientas por canal", "hermes", "tools"],
  ["Hermes · Habilidades", "hermes", "skills", "config"],
  ["Hermes · Voz", "hermes", "setup", "tts"],
  ["Hermes · Terminal", "hermes", "setup", "terminal"],
  ["Hermes · Configuración completa", "hermes", "setup"],
  ["Letta · Cuenta y modo local", "letta", "setup"],
  ["Letta · Agentes y conversaciones", "letta", "--backend", "local", "--resume"],
] as const

const opened = new Set<string>()

async function original(ctx: Context, index?: number) {
  const { dialog, toast } = ctx.ui
  const choice =
    index ??
    (await dialog.select({
      title: "Paneles originales",
      options: panels.map(([title], value) => ({ title, value: String(value) })),
    }))
  if (choice === undefined) return
  const [title, app, ...args] = panels[Number(choice)]
  if (opened.has(title)) return toast.show({ message: "El panel ya está abierto" })
  if (
    args[0] === "webapp" &&
    !(await dialog.confirm({
      title: "Abrir Hermes en el navegador",
      message:
        "Hermes puede habilitar la web e iniciar o reiniciar Gateway. Cerrar la pestaña no detiene Gateway.",
    }))
  )
    return
  const home = homedir()
  const bin = join(home, app === "hermes" ? ".local/bin/hermes" : ".npm-global/bin/letta")
  if (!existsSync(bin)) throw new Error(`No se encontró ${app}`)
  if (!process.env.WAYLAND_DISPLAY && !process.env.DISPLAY)
    throw new Error("Abre OpenCode en una sesión gráfica para usar este panel")
  const env = { ...process.env, HERMES_HOME: join(home, ".hermes") }
  for (const key of Object.keys(env))
    if (key.startsWith("OPENCODE_")) Reflect.deleteProperty(env, key)
  opened.add(title)
  const child = spawn(
    "/usr/bin/kitty",
    ["-o", "confirm_os_window_close=0", "--title", title, "--directory", home, "--", bin, ...args],
    {
      cwd: home,
      env,
      stdio: "ignore",
      detached: true,
    },
  )
  child.once("error", () => {
    opened.delete(title)
    toast.show({ message: `No se pudo abrir ${title}`, variant: "error" })
  })
  child.once("exit", (code) => {
    opened.delete(title)
    if (code && code !== 130)
      toast.show({ message: `${title} terminó con código ${code}`, variant: "error" })
  })
  child.unref()
}

async function schedules(ctx: Context, directory: string) {
  const api = ctx.client.experimental.automation
  const rows = await api.list({ directory })
  const dialog = ctx.ui.dialog
  if (!rows.length)
    return dialog.alert({
      title: "Automatizaciones",
      message: "Sin tareas. Puedes pedirme que programe una en el chat.",
    })
  const labels = { paused: "Pausada", active: "Activa", done: "Terminada" }
  const id = await dialog.select({
    title: "Automatizaciones",
    options: rows.map((job) => ({
      title: job.name,
      value: job.id,
      description: labels[job.status],
    })),
  })
  const job = rows.find((row) => row.id === id)
  if (!job || job.status === "done") return
  const paused = job.status === "paused"
  if (
    await dialog.confirm({ title: paused ? "Reanudar tarea" : "Pausar tarea", message: job.name })
  ) {
    if (paused) await api.resume({ automationID: job.id })
    else await api.pause({ automationID: job.id })
  }
}

async function menu(ctx: Context, directory: string, changed: () => void, section?: string) {
  const { dialog, toast } = ctx.ui
  const call = async <T,>(op: string, params = {}) => {
    const result = await bridge<T>(directory, { op, ...params })
    const edited = ["save", "delete", "restore"].includes(op)
    if (edited || op === "toggle" || op === "visibility") changed()
    if (edited) void bridge(directory, { op: "idle" }).catch(() => {})
    return result
  }
  const pick = (title: string, options: string[]) =>
    dialog.select({ title, options: options.map((value) => ({ title: value, value })) })
  try {
    const option =
      section ??
      (await pick("Centro de inteligencia", [
        "Recuerdos",
        "Habilidades",
        "Historial",
        "Automatizaciones",
        "Mensajería",
        "Paneles originales",
        "Configuración",
      ]))
    if (!option) return
    if (option === "Paneles originales") return await original(ctx)
    if (option === "Automatizaciones") return await schedules(ctx, directory)
    if (option === "Mensajería") {
      const name = await pick("Destino predeterminado de Hermes", [
        "Configurar Gateway…",
        ...channels,
      ])
      if (!name) return
      if (name === "Configurar Gateway…") return await original(ctx, 0)
      const text = await dialog.prompt({ title: `Mensaje · ${name}` })
      if (!text || !(await dialog.confirm({ title: `Enviar por ${name}`, message: text }))) return
      await call("send", { name, text })
    } else if (option === "Configuración") {
      const s = await call<Status>("status")
      const items = [
        ["recall", "Recuperar recuerdos", s.recall],
        ["learning", "Aprender procedimientos", s.learning],
        ["remember", "Recordar decisiones y preferencias", s.remember],
        ["semantic", "Búsqueda semántica", s.semantic && s.model],
      ] as const
      const name = await dialog.select({
        title: "Configuración · este directorio",
        options: items.map(([value, title, on]) => ({
          title,
          value,
          description: value === "semantic" && !s.model ? "Sin modelo" : on ? "Sí" : "No",
        })),
      })
      if (!name) return
      if (name === "semantic" && !s.model)
        return await dialog.alert({
          title: "Búsqueda semántica",
          message: "Falta el modelo local o su tokenizador. Se buscará por palabras.",
        })
      await call("toggle", { name })
    } else if (option === "Historial") {
      const history = await call<string[]>("history")
      if (!history.length)
        return await dialog.alert({ title: option, message: "Todavía no hay versiones." })
      const line = await dialog.select({
        title: "Versiones de recuerdos y habilidades",
        options: history.map((value) => ({
          value,
          title: value.slice(62),
          description: value.slice(41, 51),
        })),
      })
      const match = line?.match(/^(\w+) \S+ OpenCode: (memory|skill)\/(.+)$/)
      if (!match || !(await dialog.confirm({ title: "Restaurar versión", message: line! }))) return
      const [, revision, kind, name] = match
      await call("restore", { revision, kind, name })
    } else {
      const skills = option === "Habilidades"
      const kind = skills ? "skill" : "memory"
      const list = (text = "") => call<Row[]>(skills ? "skills" : "search", { text })
      const rows = await list()
      const select = (rows: Row[], first: boolean) =>
        dialog.select({
          title: option,
          options: [
            ...(first
              ? [
                  { title: "Buscar…", value: "?" },
                  { title: "Crear…", value: "+" },
                ]
              : []),
            ...rows.map((row) => ({
              title: row.name,
              value: row.name,
              description: row.hidden ? "Desactivada" : row.text.slice(0, 90),
            })),
          ],
        })
      let name = await select(rows, true)
      if (name === "?") {
        const text = await dialog.prompt({ title: "Buscar" })
        if (!text) return
        const found = await list(text)
        if (!found.length) return await dialog.alert({ title: option, message: "Sin resultados." })
        name = await select(found, false)
        rows.unshift(...found)
      }
      if (!name) return
      const row = rows.find((item) => item.name === name)
      let value = ""
      if (name === "+") {
        name = await dialog.prompt({ title: "Nombre", placeholder: "letras-minusculas-y-guiones" })
        if (!name) return
        if (rows.some((item) => item.name === name)) throw new Error("Ya existe ese nombre")
      } else {
        const actions = row?.hidden
          ? ["Activar"]
          : [
              "Ver",
              ...(skills ? ["Desactivar"] : []),
              ...(!skills || row?.learned ? ["Editar", "Eliminar"] : []),
            ]
        const action = await pick(name, actions)
        if (!action) return
        if (action === "Activar" || action === "Desactivar") {
          await call("visibility", { name })
          return
        }
        if (action === "Eliminar") {
          if (
            await dialog.confirm({
              title: "Eliminar de la vista actual",
              message: `${name} seguirá en el historial local.`,
            })
          ) {
            await call("delete", { kind, name, expected: row?.version })
            toast.show({ message: "Elemento eliminado" })
          }
          return
        }
        value = skills ? await call<string>("view", { name }) : (row?.text ?? "")
        if (action === "Ver") return await dialog.alert({ title: name, message: value })
      }
      const input = await dialog.prompt({
        title: name,
        value: skills ? value.replaceAll("\n", "\\n") : value,
        description: skills
          ? "Descripción y pasos comprobados. Usa \\n para separar líneas."
          : "Recuerdo local del proyecto.",
      })
      const text = skills ? input?.replaceAll("\\n", "\n") : input
      if (!text) return
      await call("save", { name, text, kind, expected: row?.version ?? "" })
    }
    toast.show({ message: "Acción completada" })
  } catch (error) {
    toast.show({
      message: error instanceof Error ? error.message : "Acción no disponible",
      variant: "error",
    })
  }
}

function Center(props: { ctx: Context; sessionID: string; revision: number; changed: () => void }) {
  const { ctx } = props
  const [view, update] = ctx.storage.store("center", { initial: { open: false } })
  const directory = () =>
    (ctx.data.session.get(props.sessionID)?.location ?? ctx.location ?? ctx.data.location.default())
      .directory
  const [data, { refetch }] = createResource(
    () => view.open && { directory: directory(), revision: props.revision },
    async (source) => bridge<Status>(source.directory, { op: "status" }).catch(() => null),
  )
  const stop = ctx.data.on("session.execution.succeeded", () => {
    if (view.open) void refetch()
  })
  onCleanup(stop)
  const open = (section?: string) => void menu(ctx, directory(), props.changed, section)
  const theme = ctx.theme.text
  const row = (title: string, value: string, ok: boolean, section: string) => (
    <box flexDirection="row" justifyContent="space-between" onMouseUp={() => open(section)}>
      <text fg={theme.muted}>{title}</text>
      <text fg={ok ? theme.base : theme.feedback.warning.base}>{value}</text>
    </box>
  )
  return (
    <box>
      <text
        fg={theme.base}
        onMouseUp={() =>
          void update((d) => {
            d.open = !d.open
          })
        }
      >
        <b>{view.open ? "▼ " : "▶ "}Centro de inteligencia</b>
      </text>
      <Show when={view.open}>
        <Show
          when={data()}
          fallback={
            <text fg={theme.muted}>{data.loading ? "Consultando…" : "Puente no disponible"}</text>
          }
        >
          {(s) => (
            <>
              {row(
                "Hermes · habilidades",
                s().hermes ? `${s().skills}` : "No disponible",
                s().hermes,
                "Habilidades",
              )}
              {row(
                s().localMemory ? "OpenCode · recuerdos" : "Letta · recuerdos",
                s().localMemory || s().letta ? `${s().memory}` : "No disponible",
                s().localMemory || s().letta,
                "Recuerdos",
              )}
              {row(
                "Aprendizaje",
                s().learning
                  ? `${s().learned} ${s().learned === 1 ? "nueva" : "nuevas"}`
                  : "Pausado",
                s().learning,
                "Configuración",
              )}
              <text fg={theme.muted} onMouseUp={() => open()}>
                {"  Administrar…"}
              </text>
              <text fg={theme.muted} onMouseUp={() => open("Paneles originales")}>
                {"  Paneles originales ↗"}
              </text>
            </>
          )}
        </Show>
      </Show>
    </box>
  )
}

export default Plugin.define({
  id: "local.intelligence",
  setup(ctx) {
    const [revision, update] = createSignal(0)
    const changed = () => update((previous) => previous + 1)
    ctx.keymap.layer(() => ({
      mode: "global",
      priority: 100,
      commands: [
        {
          id: "local.intelligence.open",
          title: "Centro de inteligencia",
          group: "Inteligencia",
          palette: true,
          slash: { name: "inteligencia" },
          run: () => {
            const route = ctx.ui.router.current()
            const location =
              route.type === "session" ? ctx.data.session.get(route.sessionID)?.location : undefined
            return menu(
              ctx,
              (location ?? ctx.location ?? ctx.data.location.default()).directory,
              changed,
            )
          },
        },
      ],
    }))
    return ctx.ui.slot({
      append: "sidebar.content",
      render: (input) => (
        <Center ctx={ctx} sessionID={input.sessionID} revision={revision()} changed={changed} />
      ),
    })
  },
})
