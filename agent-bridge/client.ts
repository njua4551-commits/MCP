import { spawn } from "node:child_process"
import { readFile } from "node:fs/promises"
import { homedir } from "node:os"
import { join } from "node:path"

export const channels = [
  "telegram",
  "whatsapp",
  "discord",
  "signal",
  "slack",
  "email",
  "matrix",
  "mattermost",
  "sms",
  "bluebubbles",
  "whatsapp_cloud",
]

export type Row = {
  name: string
  text: string
  hidden?: boolean
  learned?: boolean
  version?: string
}
export type Status = {
  hermes: boolean
  letta: boolean
  localMemory: boolean
  initialized: boolean
  model: boolean
  memory: number
  skills: number
  learned: number
  learning: boolean
  remember: boolean
  semantic: boolean
  recall: boolean
}
export type Request = {
  op: string
  params?: Record<string, string>
  offset?: number
  name?: string
  text?: string
  kind?: string
  revision?: string
  expected?: string
}

const base = join(homedir(), ".local/share/agent-bridge")

export async function current({ project, generation }: { project: string; generation: string }) {
  try {
    return (await readFile(join(base, "projects", project, "generation"), "utf8")) === generation
  } catch (error) {
    return generation === "" && (error as NodeJS.ErrnoException).code === "ENOENT"
  }
}

export function bridge<T>(
  directory: string,
  request: Request,
  signal?: AbortSignal,
  timeout = 32000,
) {
  return new Promise<T>((resolve, reject) => {
    const child = spawn(join(base, "venv/bin/python"), ["-I", join(base, "bridge.py")], {
      env: { HOME: homedir(), PATH: process.env.PATH, LANG: "C.UTF-8" },
      cwd: base,
      timeout,
      signal,
      stdio: ["pipe", "pipe", "ignore"],
    })
    let result = ""
    child.on("error", reject)
    child.stdin.on("error", reject)
    child.stdout.setEncoding("utf8")
    child.stdout.on("data", (chunk) => {
      result += chunk
      if (result.length > 512000) child.kill()
    })
    child.on("close", () => {
      try {
        const reply = JSON.parse(result)
        if (reply.error) reject(new Error(reply.error))
        else resolve(reply.result)
      } catch {
        reject(new Error("Sin confirmación del puente; verifica el estado antes de repetir"))
      }
    })
    child.stdin.end(JSON.stringify({ ...request, directory }))
  })
}
