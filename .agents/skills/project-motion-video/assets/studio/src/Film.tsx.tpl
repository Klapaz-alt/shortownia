import React from 'react';
import {AbsoluteFill, Audio, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {FilmProps, framesFor, framesTotal} from './schema';
const Scene: React.FC<{scene: FilmProps['scenes'][number]; config: FilmProps}> = ({scene, config}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const portrait = height > width;
  const landscape = width > height;
  const entrance = spring({frame, fps, config: {damping: 24, stiffness: 100}});
  const bodyOpacity = interpolate(frame, [8, 24], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return <AbsoluteFill style={{padding: portrait ? '210px 88px 240px' : '130px 80px', justifyContent: 'center'}}>
    <div style={{display: 'flex', flexDirection: landscape ? 'row' : 'column', gap: portrait ? 64 : 40, alignItems: landscape ? 'center' : 'stretch', transform: `translateY(${(1 - entrance) * 42}px)`, opacity: entrance}}>
      <div style={{flex: 1, minWidth: 0}}>
        <div style={{fontSize: 22, letterSpacing: 4, color: config.accent, marginBottom: 30}}>{scene.label}</div>
        <div style={{fontWeight: 700, fontSize: portrait ? 84 : 66, lineHeight: 1.08, letterSpacing: -3, overflowWrap: 'anywhere'}}>{scene.title}</div>
        <div style={{opacity: bodyOpacity, fontSize: 30, lineHeight: 1.5, marginTop: 30, overflowWrap: 'anywhere'}}>{scene.body}</div>
      </div>
      {scene.image && <div style={{width: landscape ? '44%' : '100%', height: portrait ? 540 : 330, overflow: 'hidden', borderRadius: 32, background: '#FFFFFF08'}}>
        <Img src={staticFile(scene.image)} style={{width: '100%', height: '100%', objectFit: scene.fit, objectPosition: `${scene.positionX}% ${scene.positionY}%`, transform: `scale(${1 + frame * 0.0002})`}} />
      </div>}
    </div>
  </AbsoluteFill>;
};
export const Film: React.FC<FilmProps> = (props) => {
  const {fps} = useVideoConfig();
  const duration = framesTotal(props, fps);
  const fade = Math.min(Math.round(fps * 0.75), Math.floor(duration / 3));
  let cursor = 0;
  return <AbsoluteFill style={{background: props.background, color: props.foreground, fontFamily: 'Arial, sans-serif'}}>
    <AbsoluteFill style={{background: `radial-gradient(ellipse at 95% 10%, ${props.accent}20, transparent 60%)`}} />
    <div style={{position: 'absolute', top: 72, left: 80, right: 80, fontSize: 24, letterSpacing: 2}}>{props.projectName}</div>
    {props.scenes.map((scene, index) => {
      const from = cursor;
      const length = framesFor(scene.seconds, fps);
      cursor += length;
      return <Sequence key={index} from={from} durationInFrames={length} name={scene.label || `Scene ${index + 1}`}>
        <Scene scene={scene} config={props} />
        {props.effectFile && <Sequence from={3} durationInFrames={Math.min(length - 3, fps)} name="Entrance sound">
          <Audio src={staticFile(props.effectFile)} volume={props.effectVolume} />
        </Sequence>}
      </Sequence>;
    })}
    {props.musicFile && <Audio src={staticFile(props.musicFile)} loop volume={(f) => props.musicVolume * interpolate(f, [0, fade, duration - fade, duration], [0, 1, 1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})} />}
  </AbsoluteFill>;
};
