package fr.soundlive.ptz;

import android.view.Surface;

final class NdiReceiver {
 static final boolean AVAILABLE;
 static {boolean ok=false;try{System.loadLibrary("ndi");System.loadLibrary("ptz_multiview");ok=true;}catch(UnsatisfiedLinkError e){android.util.Log.e("SoundLiveNDI","Unable to load Multiview native SDK",e);}AVAILABLE=ok;}
 static native long open(Surface surface,String ip,String name,boolean high,boolean receiveHigh);
 static native long pin(String ip,String name,boolean receiveHigh);
 static native boolean rebind(long handle,String ip,String name,boolean receiveHigh);
 static native int status(long handle);
 static native int consumers(long handle);
 static native long sessionId(long handle);
 static native int quality(long handle);
 static native int phase(long handle);
 static native int renderStatus(long handle);
 static native long dimensions(long handle);
 static native int[] monitor(long handle);
 static native long[] stats(long handle);
 static native void previewFps(long handle,int fps);
 static native void viewport(long handle,int width,int height);
 static native void histogramEnabled(long handle,boolean enabled);
 static native int[] histogram(long handle);
 static native void close(long handle);
}
