import {z} from 'zod';
const color = z.string().regex(/^#[0-9a-fA-F]{6}$/, 'Use a six-digit hex color');
export const schema = z.object({
  projectName: z.string().min(1).max(60),
  format: z.enum(['portrait', 'landscape', 'square']),
  background: color,
  foreground: color,
  accent: color,
  musicFile: z.string(),
  musicVolume: z.number().min(0).max(1),
  effectFile: z.string(),
  effectVolume: z.number().min(0).max(1),
  scenes: z.array(z.object({
    label: z.string().max(60),
    title: z.string().min(1).max(90),
    body: z.string().max(180),
    image: z.string(),
    fit: z.enum(['contain', 'cover']),
    positionX: z.number().min(0).max(100),
    positionY: z.number().min(0).max(100),
    seconds: z.number().min(2).max(30),
  })).min(1).max(24),
});
export type FilmProps = z.infer<typeof schema>;
export const framesFor = (seconds: number, fps: number) => Math.round(seconds * fps);
export const framesTotal = (p: FilmProps, fps: number) => p.scenes.reduce((n, s) => n + framesFor(s.seconds, fps), 0);
export const dimensions = (format: FilmProps['format']) => format === 'portrait'
  ? {width: 1080, height: 1920}
  : format === 'landscape' ? {width: 1920, height: 1080} : {width: 1080, height: 1080};
