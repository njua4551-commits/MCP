import type { Plugin } from "@opencode/plugin/tui"
import { createEffect, createRoot } from "solid-js"

type Selection = Record<string, string[]>

export default {
  id: "local.mcp-disconnect",
  setup(context) {
    const { client, data, renderer, storage, ui } = context
    const [saved, save] = storage.store("sessions", { initial: {} as Selection })
    const mcp = client.experimental.mcp
    type Location = ReturnType<typeof data.location.default>
    type View = { id?: string; location: Location; opened: number; changed: Set<string> }

    let current: View | undefined
    let draft: string[] = []
    let focused = true
    let queue = Promise.resolve()

    // Los cambios de estado y de pestaña pueden llegar durante una conexión.
    // Procesarlos en orden evita atribuir una respuesta al chat siguiente.
    function enqueue(work: () => Promise<void>) {
      queue = queue.then(work).catch(() => {
        ui.toast.show({ message: "No se pudo sincronizar la selección de MCP.", variant: "error" })
      })
    }

    function selection(view: View) {
      return view.id ? saved[view.id] ?? [] : draft
    }

    async function remember(id: string | undefined, names: string[]) {
      if (!id) {
        draft = names
        return
      }
      await save((sessions) => {
        if (names.length) sessions[id] = names
        else delete sessions[id]
      })
    }

    async function apply(location: Location, names: string[]) {
      const { data: servers } = await client.mcp.list({ location })
      const changes = []
      for (const { name: server, status } of servers) {
        // La configuración global y el interruptor manual controlan este servidor.
        if (server === "percepcion") continue
        const input = { location, server }
        if (!names.includes(server)) {
          if (status.status !== "disabled") changes.push(mcp.disconnect(input))
        } else if (status.status === "disabled" || status.status === "failed") {
          changes.push(mcp.connect(input))
        }
      }
      if (!changes.length) return
      const results = await Promise.allSettled(changes)
      data.location.mcp.server.invalidate(location)
      const failed = results.find((result) => result.status === "rejected")
      if (failed) throw failed.reason
    }

    function activate(view: View, created?: number) {
      const previous = current
      current = view
      enqueue(async () => {
        if (previous && previous.location.directory !== view.location.directory) {
          await apply(previous.location, [])
        }
        // En Inicio se puede elegir un MCP antes de enviar el primer mensaje.
        if (draft.length && previous && !previous.id && view.id && created && created >= previous.opened &&
            previous.location.directory === view.location.directory) {
          await remember(view.id, draft)
        }
        draft = []
        if (current === view) await apply(view.location, selection(view))
      })
    }

    const dispose = createRoot((end) => {
      createEffect(() => {
        const route = ui.router.current()
        if (route.type === "plugin") return
        const id = route.type === "session" ? route.sessionID : undefined
        const session = id ? data.session.get(id) : undefined
        if (id && !session) return
        const location = session?.location ?? context.location ?? data.location.default()
        if (current?.id === id && current?.location.directory === location.directory) return
        activate({ id, location, opened: Date.now(), changed: new Set() }, session?.time.created)
      })
      return end
    })

    const stopStatus = data.on("mcp.status.changed", (event) => {
      const view = current
      if (!focused || !view || event.location?.directory !== view.location.directory) return
      // Al restaurar varios MCP puede llegar una ráfaga de eventos sin estado.
      const pending = view.changed.size > 0
      view.changed.add(event.data.server)
      if (pending) return
      enqueue(async () => {
        const changed = view.changed
        view.changed = new Set()
        const { data: servers } = await client.mcp.list({ location: view.location })
        const names = selection(view)
        const next = new Set(names)
        for (const { name, status } of servers) {
          if (name === "percepcion" || !changed.has(name)) continue
          if (status.status === "connected") next.add(name)
          if (status.status === "disabled") next.delete(name)
        }
        if (names.length !== next.size || names.some((name) => !next.has(name))) {
          await remember(view.id, [...next])
        }
      })
    })
    const stopDelete = data.on("session.deleted", ({ data }) => {
      enqueue(() => remember(data.sessionID, []))
    })

    function blur() {
      focused = false
    }
    function focus() {
      focused = true
      const view = current
      if (view) enqueue(() => apply(view.location, selection(view)))
    }
    renderer.on("blur", blur)
    renderer.on("focus", focus)
    return async () => {
      dispose()
      stopStatus()
      stopDelete()
      renderer.off("blur", blur)
      renderer.off("focus", focus)
      await queue
      // El servicio sigue vivo al salir de la terminal. El cierre no es una
      // desactivación manual: el listener ya está retirado y la selección guardada.
      if (renderer.isDestroyed && focused && current) await apply(current.location, [])
    }
  },
} satisfies Parameters<typeof Plugin.define>[0]
