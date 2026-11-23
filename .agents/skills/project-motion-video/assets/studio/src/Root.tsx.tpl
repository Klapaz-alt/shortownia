import {Composition} from 'remotion';
import {Film} from './Film';
import {schema, framesTotal, dimensions} from './schema';
export const Root = () => (
  <Composition
    id="ProjectFilm"
    component={Film}
    schema={schema}
    fps={30}
    width={1080}
    height={1920}
    durationInFrames={360}
    calculateMetadata={({props}) => {
      const parsed = schema.parse(props);
      return {...dimensions(parsed.format), durationInFrames: framesTotal(parsed, 30), props: parsed};
    }}
    defaultProps={{
      projectName: 'Your project',
      format: 'portrait',
      background: '#111827',
      foreground: '#F8FAFC',
      accent: '#5EEAD4',
      musicFile: '',
      musicVolume: 0.15,
      effectFile: '',
      effectVolume: 0.6,
      scenes: [
        {label: 'INTRODUCING', title: 'Ideas, in motion.', body: 'Replace this sample with the project’s real promise.', image: 'images/demo.svg', fit: 'contain', positionX: 50, positionY: 50, seconds: 4},
        {label: 'SHOW THE PROOF', title: 'Make it tangible.', body: 'Show an actual workflow, screen or supported result.', image: 'images/demo.svg', fit: 'contain', positionX: 50, positionY: 50, seconds: 4},
        {label: 'NEXT STEP', title: 'Build what comes next.', body: 'Give your audience a clear action.', image: '', fit: 'contain', positionX: 50, positionY: 50, seconds: 4},
      ],
    }}
  />
);
