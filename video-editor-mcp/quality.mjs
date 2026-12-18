import { z } from "zod";

const path = z.string().min(1).max(2048);
const output = path;
const common = { input: path };
export const quality = {
  video_review_av: {
    description:"Cruza un informe temporal local con su vídeo por SHA256. Propone tiempos para video_frames y desfases candidatos, sin certificar sincronía.",
    inputSchema:{...common,report:path,start:z.number().nonnegative().optional(),end:z.number().positive().optional(),
      marks:z.array(z.number().nonnegative()).max(24).optional()},readOnly:true
  },
  video_probe: { description:"Metadatos ampliados y compatibles de un medio local; informa VFR, orientación y color.", inputSchema: common, readOnly:true },
  video_loudness: { description:"Mide LUFS/pico con loudnorm y opcionalmente crea una normalización nueva.", inputSchema:{...common,output:output.optional(),target:z.number().min(-60).max(-5).optional(),dry_run:z.boolean().default(true)}, readOnly:false },
  video_frames: { description:"Extrae una hoja de contactos real en tiempos o intervalo.", inputSchema:{...common,output,times:z.array(z.number().min(0)).max(100).optional(),interval:z.union([z.tuple([z.number().min(0),z.number().min(0)]),z.tuple([z.number().min(0),z.number().min(0),z.number().positive()]),z.object({start:z.number().min(0),end:z.number().min(0),step:z.number().positive().optional()})]).optional(),dry_run:z.boolean().default(true)}, readOnly:false },
  video_rhythm: { description:"Detecta cortes y calcula duración, media, desviación y cadencia.", inputSchema:{...common,threshold:z.number().min(0).max(1).optional()}, readOnly:true },
  video_compare: { description:"Compara metadatos y diferencias entre dos versiones.", inputSchema:{a:path,b:path}, readOnly:true },
  video_silence: { description:"Lista silencios y propone cortes; nunca corta automáticamente.", inputSchema:{...common,threshold:z.number().min(-100).max(0).optional(),min_duration:z.number().positive().max(120).optional()}, readOnly:true },
  video_scenes: { description:"Lista cambios de plano como propuesta.", inputSchema:{...common,threshold:z.number().min(0).max(1).optional()}, readOnly:true },
  video_proxy: { description:"Crea o reutiliza por hash un proxy H.264 con GOP corto sin tocar el original.", inputSchema:{...common,output,height:z.number().int().min(144).max(2160).optional(),dry_run:z.boolean().default(true)}, readOnly:false },
  video_normalize_media: { description:"Convierte a un intermedio estable, CFR, 48 kHz, faststart y conserva el original.", inputSchema:{...common,output,height:z.number().int().min(144).max(4320).optional(),fps:z.number().positive().max(120).optional(),dry_run:z.boolean().default(true)}, readOnly:false },
};
