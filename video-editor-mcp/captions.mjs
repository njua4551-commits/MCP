import { z } from "zod";

const path = z.string().min(1).max(2048);
const language = z.string().regex(/^[A-Za-z-]{1,16}$/).default("auto");
const style = z.enum(["sobrio", "palabra-a-palabra"]).default("sobrio");

export const captions = {
  video_transcribe: {
    description: "Transcribe un medio local con Whisper, conservando marcas de tiempo por palabra.",
    inputSchema: {
      input: path,
      output: path,
      language,
      model: z.enum(["base", "small"]).default("base"),
      word_timestamps: z.boolean().default(true),
      terms: z.array(z.string().min(1).max(120)).max(100).default([]),
      dry_run: z.boolean().default(false),
    },
    readOnly: false,
  },
  video_captions: {
    description: "Genera subtítulos SRT o ASS desde palabras cronometradas, con estilo y zona segura.",
    inputSchema: {
      input: path,
      output: path,
      format: z.enum(["srt", "ass"]).optional(),
      style,
      platform: z.enum(["generic", "youtube", "tiktok", "reels"]).default("generic"),
      preview: z.boolean().default(false),
      preview_output: path.optional(),
      dry_run: z.boolean().default(false),
    },
    readOnly: false,
  },
};
