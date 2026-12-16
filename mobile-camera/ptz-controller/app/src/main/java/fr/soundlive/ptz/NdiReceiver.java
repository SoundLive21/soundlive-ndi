package fr.soundlive.ptz;

import android.view.Surface;

final class NdiReceiver {
 static final boolean AVAILABLE;
 static {boolean ok=false;try{System.loadLibrary("ptz_multiview");ok=true;}catch(UnsatisfiedLinkError e){}AVAILABLE=ok;}
 static native long open(Surface surface,String ip,String name,boolean high);
 static native int status(long handle);
 static native void close(long handle);
}
