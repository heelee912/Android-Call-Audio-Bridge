import android.content.Context;
import android.media.*;
import android.os.Looper;
import java.io.*;
import java.util.Base64;
import android.app.Application;
import java.lang.reflect.Field;
import java.util.concurrent.atomic.AtomicLong;

// One short-lived, wired-to-stdio ARLab worker per phone. No listening port or audio files.
public final class ArlabCall extends Application {
    @Override public android.content.AttributionSource getAttributionSource() {
        return new android.content.AttributionSource.Builder(android.os.Process.myUid())
            .setPackageName(getPackageName()).build();
    }
    @Override public String getOpPackageName(){return getPackageName();}
    static final int RATE=16000;
    static final AtomicLong lastFrame=new AtomicLong();
    static AudioManager manager;
    static AudioRecord down;
    static AudioTrack up;
    static AudioDeviceInfo phoneOutput() {
        for(AudioDeviceInfo d:manager.getDevices(AudioManager.GET_DEVICES_OUTPUTS))
            if(d.getType()==AudioDeviceInfo.TYPE_TELEPHONY && d.isSink())return d;
        throw new IllegalStateException("no Telephony TX endpoint");
    }

    static AudioFormat format(int channels) {
        return new AudioFormat.Builder().setSampleRate(RATE).setChannelMask(channels)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build();
    }
    static void setup() throws Exception {
        if (android.os.Process.myUid()!=2000) throw new SecurityException("requires shell");
        Looper.prepareMainLooper();
        Class<?> at=Class.forName("android.app.ActivityThread");
        Object thread=at.getMethod("systemMain").invoke(null);
        Context system=(Context)at.getMethod("getSystemContext").invoke(thread);
        Context shell=system.createPackageContext("com.android.shell",0);
        if(shell.getApplicationInfo().uid!=android.os.Process.myUid())
            throw new SecurityException("shell package UID mismatch");
        // systemMain defaults to the system package. Attribute audio to the actual shell UID.
        Application app=new ArlabCall();
        java.lang.reflect.Method attach=Application.class.getDeclaredMethod("attach",Context.class);
        attach.setAccessible(true);
        attach.invoke(app,shell);
        Field initial=at.getDeclaredField("mInitialApplication");
        initial.setAccessible(true);
        initial.set(thread,app);
        if(!"com.android.shell".equals(android.content.AttributionSource.myAttributionSource().getPackageName()))
            throw new IllegalStateException("unexpected attribution");
        manager=shell.getSystemService(AudioManager.class);
        if(!Boolean.TRUE.equals(AudioManager.class.getMethod("isPstnCallAudioInterceptable").invoke(manager)))
            throw new UnsupportedOperationException("no PSTN audio");
    }
    static void check() throws Exception {
        phoneOutput();
        if(manager.getMode()!=AudioManager.MODE_NORMAL)throw new IllegalStateException("busy");
        AudioTrack track=new AudioTrack.Builder().setAudioFormat(format(AudioFormat.CHANNEL_OUT_MONO))
            .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).build()).build();
        try {
            if(track.getState()!=AudioTrack.STATE_INITIALIZED)throw new IOException("track not initialized");
            AudioRecord rec=new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_DOWNLINK)
                .setAudioFormat(format(AudioFormat.CHANNEL_IN_MONO)).build();
            try {
                if(rec.getState()!=AudioRecord.STATE_INITIALIZED)throw new IOException("record not initialized");
            }finally{rec.release();}
        }finally{track.release();}
        System.out.println("CHECK mode="+manager.getMode());
    }
    static final BufferedReader input=new BufferedReader(new InputStreamReader(System.in,java.nio.charset.StandardCharsets.US_ASCII));
    static byte[] readFrame() throws IOException {
        String line=input.readLine();
        if(line==null)throw new EOFException();
        if(line.length()!=1708)throw new IOException("bad frame length");
        byte[] frame=Base64.getDecoder().decode(line);
        if(frame.length!=1280)throw new IOException("bad PCM size");
        return frame;
    }
    static void sendFrame(byte[] frame) throws IOException {
        System.out.println(Base64.getEncoder().encodeToString(frame));
        if(System.out.checkError())throw new IOException("output closed");
    }
    static void pump(AudioTrack track) {
        try {
            for(;;) {
                byte[] frame=readFrame();
                lastFrame.set(android.os.SystemClock.elapsedRealtime());
                if(manager.getMode()!=AudioManager.MODE_IN_CALL)break;
                int offset=0;
                while(offset<frame.length) {
                    int count=track.write(frame,offset,frame.length-offset);
                    if(count<=0) throw new IOException("write "+count);
                    offset+=count;
                }
            }
        } catch(EOFException done) {
        } catch(Exception ex) {ex.printStackTrace();}
        System.exit(0);
    }
    static void relay(boolean demo) throws Exception {
        for(int i=0;i<30 && manager.getMode()!=AudioManager.MODE_IN_CALL;i++)
            android.os.SystemClock.sleep(100);
        if(manager.getMode()!=AudioManager.MODE_IN_CALL)throw new IllegalStateException("not in call");
        AudioDeviceInfo tx=phoneOutput();
        up=new AudioTrack.Builder().setAudioFormat(format(AudioFormat.CHANNEL_OUT_MONO))
            .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setBufferSizeInBytes(6400).build();
        if(!up.setPreferredDevice(tx))throw new IOException("Telephony TX rejected");
        down=(AudioRecord)AudioManager.class.getMethod("getCallDownlinkExtractionAudioRecord",AudioFormat.class)
            .invoke(manager,format(AudioFormat.CHANNEL_IN_MONO));
        down.startRecording();
        up.play();
        up.write(new byte[6400],0,6400);
        for(int i=0;i<12 && (up.getRoutedDevice()==null || up.getRoutedDevice().getId()!=tx.getId());i++)
            android.os.SystemClock.sleep(40);
        if(up.getRoutedDevice()==null || up.getRoutedDevice().getId()!=tx.getId())
            throw new IOException("Telephony TX is not active");
        if(down.getRecordingState()!=3 || up.getPlayState()!=3) throw new IOException("audio not running");
        System.out.println("READY");
        System.out.flush();
        long start=android.os.SystemClock.elapsedRealtime();
        lastFrame.set(start);
        new Thread(()->pump(up)).start();
        new Thread(()->{
            while(manager.getMode()==AudioManager.MODE_IN_CALL) {
                long now=android.os.SystemClock.elapsedRealtime();
                if((demo && now-start>90000) || now-lastFrame.get()>3500)break;
                AudioDeviceInfo route=up.getRoutedDevice();
                if(route==null || route.getId()!=tx.getId())break;
                android.os.SystemClock.sleep(200);
            }
            System.exit(0);
        }).start();
        byte[] frame=new byte[1280];
        while(manager.getMode()==AudioManager.MODE_IN_CALL) {
            int offset=0;
            while(offset<frame.length){
                int n=down.read(frame,offset,frame.length-offset);
                if(n<=0)throw new IOException("read "+n);
                offset+=n;
            }
            sendFrame(frame);
        }
    }
    public static void main(String[] args) {
        int status=0;
        try {
            setup();
            for(String name:new String[]{"getCallUplinkInjectionAudioTrack","getCallDownlinkExtractionAudioRecord"})
                AudioManager.class.getMethod(name,AudioFormat.class);
            if(args.length==1 && args[0].equals("bridge"))relay(true);
            else if(args.length==1 && args[0].equals("call"))relay(false);
            else if(args.length==1 && args[0].equals("transport-test")){
                for(int i=0;i<54;i++)sendFrame(readFrame());
            } else check();
        } catch(Throwable e){e.printStackTrace();status=1;}
        finally {
            if(down!=null)down.release();
            if(up!=null)up.release();
        }
        System.exit(status);
    }
}
