#!/usr/bin/env python3
"""Afterimage | original, sample-free stereo score for the ten-take study.
Generate with Python, NumPy and SciPy. FFmpeg is used only as an EBU R128
meter. There are no sound files, sample banks or encoded waveforms as inputs.
The first and final bars frame ten four-bar chapters. Meter is 4/4.
"""
import math
from functools import lru_cache
from pathlib import Path
import re,subprocess
import numpy as np
from scipy import signal
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

SR=48000
BPM=96
BEAT=60/BPM
BAR=4*BEAT
DURATION=42*BAR
N=round(DURATION*SR)
TARGET=-17.0
TAU=2*np.pi
RNG=np.random.default_rng(2960519)
OUT=Path(__file__).resolve().with_name("score.wav")
mix,room,echo=(np.zeros((2,N),np.float32) for _ in range(3))
def tvec(seconds):
    return np.arange(round(seconds*SR),dtype=np.float64)/SR
def hz(key):
    return 440.*2**((key-69.)/12.)
def ease(x):
    x=np.clip(x,0.,1.)
    return x*x*(3.-2.*x)
def filt(x,cut,mode='lowpass',order=2):
    sos=signal.butter(order,cut,btype=mode,fs=SR,output='sos')
    return signal.sosfilt(sos,x,axis=-1).astype(np.float32)
def noise(t,cut,mode='bandpass'):
    x=filt(RNG.standard_normal(len(t),dtype=np.float32),cut,mode)
    return x/max(1e-8,float(x.std()))
def layer(t0,x,level,pan=0.,send=0.,delay=0.):
    # Equal-power panning, with independent pre-fader colour sends.
    at=round(SR*t0);offset=max(0,-at);at=max(at,0)
    count=min(len(x)-offset,N-at)
    if count<=0:return
    x=np.asarray(x[offset:offset+count],dtype=np.float32)
    a=(pan+1)*np.pi/4
    for c,g in enumerate((np.cos(a),np.sin(a))):
        y=x*np.float32(level*g);sl=slice(at,at+count)
        mix[c,sl]+=y
        if send:room[c,sl]+=y*send
        if delay:echo[c,sl]+=y*delay
def envelope(t,attack,hold,release):
    return ease(t/attack)*(1.-ease((t-hold)/release))
def chime(key,start,level,pan=0.,tone=0.,sustain=1.,send=.30,delay=.18):
    # Muted glass/wood key. Slight inharmonicity decays more quickly than
    # its fundamental, and note onsets have a short felt-like contact noise.
    t=tvec(2.75*sustain+.035);w=TAU*hz(key);a=RNG.uniform(-1.,1.)
    p=w*t+.034*np.sin(TAU*(3.1+.17*a)*t)
    attack=(.0058+.002*abs(a))*(1.-.33*tone)
    y=np.sin(p+(.27+.24*tone)*np.exp(-t/.066)*np.sin(2.013*p))*.76
    y+=.18*np.sin(p*1.0016+.14)*np.exp(-t/.88)
    y+=(.168+.08*tone)*np.sin(p*2.0017+.50)*np.exp(-t/(.213*sustain))
    y+=(.078+.04*tone)*np.sin(p*3.982-.36)*np.exp(-t/.098)
    y+=.035*np.sin(p*5.435+.71)*np.exp(-t/.065)
    y+=.024*noise(t,[770,3300])*np.exp(-t/.014)
    y*=np.exp(-t/(.438*sustain))*envelope(t,attack,t[-1]-.075,.074)
    layer(start,y,level,pan,send,delay)
def pad(chord,start,duration,gain,opening=0.):
    # Slow asymmetric swelling. Voices retain a common centre while independent
    # oscillator drift and harmonic envelopes keep the stereo field alive.
    t=tvec(duration+1.43)
    for j,note in enumerate(chord):
        key=hz(note);phi=RNG.uniform(0,TAU,6)
        f=TAU*key
        p=f*t+.062*np.sin(TAU*(.32+.014*j)*t+phi[0])
        spread=.00255+.00022*j
        a=.44+.085*j+.04*opening
        e=envelope(t,a,duration-.21,1.53)
        e*=.83+.11*np.sin(TAU*.155*t+phi[1])+.035*np.sin(TAU*.67*t+phi[0])
        # Suppress high partials in the upper voices so the keys stay clear.
        colour=(.5+.4*np.cos(TAU*.197*t+phi[2]))*(1.-.103*j)
        common=.57*np.sin(p+phi[0])+.116*colour*np.sin(2*p+phi[1])
        common+=.038*colour*np.sin(p*3.002+phi[2])
        for side in (-1,1):
            x=common+.41*np.sin((1+side*spread)*p+phi[3+side])
            x+=.087*colour*np.sin((2.+side*.0036)*p+phi[5])
            pan=side*(.40+.09*(j%3))+.075*(j-1.5)
            layer(start+.02*j,x*e,gain*(1.-.077*j),pan,.25)
@lru_cache(None)
def bass_signal(note,length100):
    duration=length100/100
    t=tvec(duration+.25);p=TAU*hz(note)*(t+.00017*(1.-np.exp(-t/.055)))
    y=np.sin(p)+.22*np.sin(2*p+.09)+.077*np.sin(3*p+.16)*np.exp(-t/.30)
    y+=.049*np.sin(4*p)*np.exp(-t/.1)
    return (y*envelope(t,.026,duration-.02,.25)*(.83+.17*np.exp(-t/.42))).astype('f')
def bass(note,start,beats,gain):
    layer(start,bass_signal(note,round(100*BEAT*beats)),gain,0.,.014)
@lru_cache(None)
def drum():
    t=tvec(.65)
    # A smooth pitch drop and an independent soft beater. No sample playback.
    p=TAU*(47*t+2.55*(1.-np.exp(-t/.037))+.16*(1.-np.exp(-t/.004)))
    body=(np.sin(p)+.13*np.sin(2*p+.11)*np.exp(-t/.05))*np.exp(-t/.126)
    mallet=.055*np.sin(TAU*370*t+2.2*np.sin(TAU*98*t))*np.exp(-t/.011)
    return ((body+mallet)*envelope(t,.0028,.53,.107)).astype('f')
def kick(start,gain):layer(start,drum(),gain)
def tick(start,gain,pan,open_=False):
    t=tvec(.27 if open_ else .110);d=.052 if open_ else .019
    h=noise(t,[5400,11900])
    h+=.12*np.sin(TAU*5621*t+1.5*np.sin(TAU*3614*t))
    layer(start,h*envelope(t,.0024,t[-1]-.02,.018)*np.exp(-t/d),gain,pan,.11,.06)
def rim(start,gain,pan):
    t=tvec(.26);p=TAU*t
    y=(.63*np.sin(426*p)+.25*np.sin(783*p+.11)+.22*np.sin(1318*p))*np.exp(-t/.037)
    y+=.48*noise(t,[1350,6100])*np.exp(-t/.026)
    y+=.13*noise(t,[3200,7000])*np.exp(-t/.072)
    layer(start,y*envelope(t,.002,.214,.04),gain,pan,.18,.04)
def swell(end,amplitude,pan=.2,duration=1.60):
    t=tvec(duration+.63)
    x=noise(t,[800,4150],mode='bandpass')*.41+noise(t,[215,1000])*.45
    a=ease(t/duration)**2*np.exp(-np.maximum(0,t-duration)/.20)
    layer(end-duration,x*a*(1.-ease((t-duration-.40)/.22)),amplitude,pan,.5,.03)
# Root, pad voicing, broken chord, four sparse lead tones. These are written
# specifically for the cue. Notes use MIDI numbering; C4 is 60.
H={
 'D': (38,[54,57,61,64],[57,62,66,69,73],[76,73,69,66]),
 'F': (42,[54,57,62,64],[54,57,62,64,69],[73,69,66,64]),
 'B': (35,[50,54,57,61],[54,59,62,66,69],[73,74,69,66]),
 'G': (31,[50,55,59,66],[55,59,62,66,69],[71,69,66,62]),
 'A': (33,[52,57,61,66],[52,57,61,64,69],[76,73,69,71]),
 'E': (40,[52,55,59,62],[55,59,64,66,71],[74,71,67,66]),
 'C': (37,[52,57,61,64],[52,57,61,64,69],[73,76,71,69]),
 'S': (33,[52,57,62,67],[55,57,62,64,69],[71,74,69,64]),
 'R': (38,[50,57,62,66],[54,57,62,66,69],[69,66,64,62])}
# The energy curve opens in three waves. Each two-and-a-half second cell
# forms part of a longer phrase rather than giving every cut a stinger.
chapters=[
 ('DCBG',.71,.69,.56,0), ('DAEG',.84,.84,.74,1),
 ('BFGA',.94,.94,.90,2), ('DGES',.95,.97,.95,1),
 ('BGDA',.83,.81,.74,3), ('EFGA',.62,.62,.38,4),
 ('DCEG',.83,.84,.80,0), ('BFGA',.96,.97,.95,2),
 ('DGBA',1.00,1.0,1.00,1), ('EFGR',.91,.93,.83,3)]
patterns=[
 [(0,1,.88),(1.50,3,.56),(2.5,2,.70),(3.75,4,.37)],
 [(.0,1,.75),(.75,2,.46),(1.5,3,.66),(2.50,0,.57),(3.0,2,.49),(3.75,3,.36)],
 [(0,0,.83),(.5,1,.46),(1.5,3,.63),(2.,2,.69),(2.75,4,.43),(3.50,1,.56)],
 [(.0,1,.81),(1.25,0,.36),(1.5,2,.58),(2.75,3,.66),(3.5,2,.46)],
 [(.0,0,.83),(1.75,3,.48),(2.50,2,.56)]]
# Opening: two distant felt notes, followed by the downbeat at 2.500 s.
pad(H['D'][1],-.18,2.41,.022,1)
chime(69,.072,.084,-.17,.28,1.68,.62,.26)
chime(76,.732,.053,.32,.35,1.48,.50,.19)
chime(73,1.63,.042,-.06,.11,1.02,.54,.22)
swell(2.48,.0095,-.21,1.87)
for section,(changes,melody,pulse,percussion,pattern) in enumerate(chapters):
    chapter_start=BAR*(1+section*4)
    if section>0:
        swell(chapter_start-.018,.0076 if section in (2,5,6,8) else .0045,(-1)**section*.32,1.03+(section%3)*.23)
    for bar,letter in enumerate(changes):
        start=chapter_start+bar*BAR;root,chord,arpeggio,lead=H[letter]
        down=(bar==0);last=(section==9 and bar==3)
        def time(b,swing=0.):
            return start+(b+swing)*BEAT
        def jitter():return float(RNG.uniform(-.007,.007))
        pad(chord,start-.137,BAR+.033,.0211*(.86+melody*.21))
        # Long, tuneful bass line with an occasional quiet pickup.
        if section==5 and bar==0:
            bass(root,start+.06,2.88,.073)
        elif last:
            bass(root,start+.018,3.63,.119)
        else:
            bass(root,start+.026,1.94 if bar%2 else 2.21,.121*pulse)
            bass(root+(7 if bar==1 and section in (1,3,6,8) else 0),time(2.53),1.04,.088*pulse)
            if bar==3 and section in (1,2,6,7,8):
                bass(root+12,time(3.62),.14,.048*pulse)
        # A small change in the answering beat every other bar.
        use=pattern if bar in (0,2) else (pattern+1 if pattern<3 else 0)
        for j,(b,n,v) in enumerate(patterns[use]):
            if last and j>1:continue
            if bar==3 and b>3.28:continue
            if section==0 and bar==0 and j>2:continue
            if section==5 and bar in (0,1) and j>1:continue
            if j==0 and bar==2:n=2
            note=arpeggio[n];p=(-1 if j%2 else 1)*(.10+.03*(section%3))
            if bar%2:p=-p
            chime(note,time(b,.019 if b%1==.5 else 0)+jitter(),.069*melody*v,p,.26,1.1 if j==0 else .84,.30,.167)
        # A two-note question and a lower response. Leave room for the close-ups.
        if bar==0:
            chime(lead[0],start+.025,.061*melody,-.16,.34,1.75,.46,.233)
            if section not in (0,5):chime(lead[1],time(1.5)+.016,.043*melody,.21,.21,1.32,.43,.17)
        elif bar==1 and section not in (2,5,7):
            chime(lead[2],time(2.01),.043*melody,.095,.19,1.48,.35,.23)
        elif bar==2:
            chime(lead[1],time(.51),.056*melody,-.22,.31,1.2,.39,.21)
            if section%2==0:chime(lead[2],time(2.27),.044*melody,.21,.14,1.54,.47,.17)
        elif bar==3 and not last:
            chime(lead[3],time(.75),.046*melody,.17,.18,1.48,.46,.21)
        # Quiet downbeats, displaced second pulse and rim on three. The bridge
        # removes the backbeat for contrast. Quantized cuts are never delayed.
        if not (section==5 and bar<2):
            kick(start,.167*percussion*(1.05 if down else .95))
            if not last and not (bar==3 and section in (4,8)):
                kick(time(2.5 if section in (1,4,6,9) else 2),.118*percussion)
            if bar==2 and section in (2,3,7,8):kick(time(3.25),.063*percussion)
        if not last and section!=5:
            rim(time(2)+.013+jitter(),.058*percussion,-.105)
            if bar==1 and section not in (0,4):rim(time(3.75),.022*percussion,.18)
        for j in range(4):
            if last and j>0:continue
            if section in (0,5) and j%2:continue
            if bar==3 and j==3:continue
            tick(time(j+.5,.020)+jitter(),(.0135 if j%2 else .0175)*percussion,(-1)**j*.36,j==3 and bar==2)
            if j==1 and section in (2,3,7,8):
                tick(time(j+.75)+jitter(),.0075*percussion,-.17)
# Closing bar begins at 102.5 seconds. The final bass and D4 settle early
# enough to let the chamber decay into silence before the last sample.
end=41*BAR
pad([50,54,57,64],end-.225,.93,.0165)
chime(62,end+.006,.096,-.035,.12,1.80,.50,.07)
chime(69,end+.092,.049,.19,.15,1.60,.49,.056)
chime(76,end+.335,.034,-.17,.10,1.40,.45,.062)
bass(38,end+.019,1.87,.079)

# Alternating filtered delays. Shared stereo early reflections are followed by
# independently synthesized, exponentially damped diffusion tails.
echo=filt(filt(echo,340,'highpass'),4300)
for j,(beats,amount) in enumerate([(.75,.64),(1.5,.36),(2.25,.19),(3.,.085)]):
    lag=round(beats*BEAT*SR)
    source=echo[::-1] if j%2==0 else echo
    mix[:,lag:]+=source[:,:-lag]*amount
    room[:,lag:]+=source[:,:-lag]*(amount*.27)
del echo
room=filt(room,172,'highpass')
for c in range(2):
    t=tvec(2.97)
    def decay(f1,f2,rt,delay):
        y=noise(t,[f1,f2])*np.exp(-6.908*t/rt)*ease((t-delay)/.033)
        return y/np.sqrt(np.sum(y*y))
    impulse=.68*decay(170,2100,2.64,.023)+.40*decay(1700,7400,1.43,.024)+.18*decay(7200,11600,.86,.029)
    for j,sec in enumerate((.017,.025,.033,.047,.066,.078,.095)):
        impulse[round(SR*(sec+(.0037 if j%2==c else .0009)))]+=(-1)**(j+c)*.22*.852**j
    send=.68*room[c]+.32*room[1-c]
    mix[c]+=signal.oaconvolve(send,impulse.astype('f'),mode='full')[:N]*.57
del room
mix=filt(mix,29,'highpass',2)
mix=filt(mix,15800,'lowpass',2)
# Link both channels and follow smoothed loudness, in 10 ms windows.
hop=480
energy=np.mean(mix.reshape(2,-1,hop)**2,axis=(0,2))
rms=np.sqrt(gaussian_filter1d(energy,9.0)+1.e-12)
gain=np.minimum(1.,(.086/np.maximum(rms,1.e-6))**.42)
gain=gaussian_filter1d(gain,4.5)
mix*=np.interp(np.arange(N)/hop,np.arange(len(gain)),gain).astype('f')
fade=round(SR*1.97)
mix[:,-fade:]*=ease(np.linspace(1.,0.,fade)).astype('f')
mix[:,:4800]*=ease(np.arange(4800)/4800).astype('f')
def meter(x):
    # Measure, never apply, EBU normalization. The measured file is exactly
    # the interleaved signed 16-bit signal that is written to the WAV.
    args=['ffmpeg','-nostdin','-nostats','-hide_banner','-f','s16le','-ar',str(SR),'-ac','2','-i','pipe:0',
          '-filter:a','ebur128=peak=true:framelog=verbose','-f','null','-']
    output=subprocess.run(args,input=x.tobytes(),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True).stderr.decode()
    return tuple(float(re.findall(p,output)[-1]) for p in (r'I:\s*(-?[0-9.]+) LUFS',r'Peak:\s*(-?[0-9.]+) dBFS',r'LRA:\s*([0-9.]+) LU'))
def render(mult):
    y=mix*mult
    # Linked 4 ms lookahead and a 33 ms release. A conservative -2.5 dB
    # sample ceiling leaves headroom for inter-sample peak reconstruction.
    block=48
    peak=np.abs(y).reshape(2,-1,block).max(axis=(0,2))
    hold=maximum_filter1d(peak,11)
    cap=np.minimum(1.,.745/np.maximum(hold,1.e-6))
    a=1.-np.exp(-1./33.)
    for k in range(1,len(cap)):
        cap[k]=min(cap[k],cap[k-1]+(1.-cap[k-1])*a)
    if np.min(cap)<1:
        cap=gaussian_filter1d(cap,1.5)
        y*=np.interp(np.arange(N)/block,np.arange(len(cap)),cap).astype('f')
    y=y.T.copy()*np.float32(32767.)
    y+=RNG.random(y.shape,dtype=np.float32)-RNG.random(y.shape,dtype=np.float32)
    y[:2]=0;y[-2:]=0
    return np.rint(y).clip(-32768,32767).astype('<i2')
level=.13/np.sqrt(np.mean(mix**2))
for trial in range(5):
    pcm=render(level);lufs,peak,lra=meter(pcm)
    print(f'Pass {trial+1}   {lufs:.1f} LUFS   {peak:.1f} dBTP   LRA {lra:.1f} LU',flush=True)
    if abs(lufs-TARGET)<.12 and peak< -1.6:break
    level*=10**((TARGET-lufs)/20.)
assert abs(lufs-TARGET)<.35 and peak< -1.5
assert pcm.shape==(5040000,2)
wavfile.write(OUT,SR,pcm)
print(f'{OUT.name}   {N/SR:.3f} seconds   {SR} Hz   2 channels   {N} samples per channel',flush=True)

