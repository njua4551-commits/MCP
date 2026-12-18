import { z } from "zod";

const path = z.string().min(1).max(2048);
const frame = z.number().int().min(0).max(100000000);
const profile = z.object({
  width: z.number().int().min(160).max(7680).default(1080),
  height: z.number().int().min(90).max(7680).default(1920),
  fps_num: z.number().int().min(1).max(120).default(30),
  fps_den: z.number().int().min(1).max(120).default(1),
}).strict();
const keyframe = z.object({
  frame, x: z.number().min(0).max(1).default(0), y: z.number().min(0).max(1).default(0),
  scale: z.number().positive().max(20).default(1), opacity: z.number().min(0).max(1).default(1),
}).strict();
const clip = z.object({
  id: z.string().regex(/^[A-Za-z][A-Za-z0-9_-]{0,47}$/),
  input: path, track: z.number().int().min(0).max(2),
  start: frame, end: frame,
  source_in: frame.default(0), source_out: frame.optional(),
  gain_db: z.number().min(-60).max(12).optional(),
  keyframes: z.array(keyframe).max(100).default([]),
  source: z.object({size:z.number().int().nonnegative(),mtime_ns:z.number().int().nonnegative()}).optional(),
}).strict();
const manifest = z.object({
  profile: profile.default({}),
  tracks: z.tuple([z.literal("base"), z.literal("overlay"), z.literal("audio")]),
  clips: z.array(clip).min(1).max(200),
}).strict();

export const timeline = {
  video_project_build: {
    description: "Construye un proyecto MLT gestionado de 3 pistas base/overlay/audio con affine, qtblend y keyframes; dry_run por defecto.",
    inputSchema: z.object({output:path, manifest, dry_run:z.boolean().default(true)}).strict(),
    readOnly: false,
  },
  video_project_validate: {
    description: "Valida un proyecto gestionado reconstruyéndolo desde su manifiesto y, opcionalmente, comprobando melt.",
    inputSchema: z.object({project:path, check_melt:z.boolean().default(true)}).strict(),
    readOnly: true,
  },
  video_timeline_render: {
    description: "Renderiza un rango [start,end) de cuadros desde una línea declarativa validada.",
    inputSchema: z.object({project:path, output:path, start:frame.default(0), end:frame.optional(), dry_run:z.boolean().default(true)}).strict(),
    readOnly: false,
  },
};

export { manifest };
