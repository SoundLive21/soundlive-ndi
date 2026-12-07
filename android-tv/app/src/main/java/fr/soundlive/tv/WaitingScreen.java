package fr.soundlive.tv;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.Build;
import android.view.View;
import org.json.JSONArray;
import org.json.JSONObject;

/** Native counterpart of ecran.py's SoundLive-NDI waiting page. */
final class WaitingScreen extends View {
    private static final int PINK=0xffffc0cd, SOFT=0xffdfcbd1;
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
    private String reader=Build.MODEL, group="", output="", status="En attente du flux vidéo";
    private String connection="Lecteur non associé à la régie";
    private int connectionColor=0xffffacb8;
    private String[] qr;
    private String lastDetails=null, lastFallback=null;
    private Shader background;

    WaitingScreen(Context context){super(context);setFocusable(false);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);updateDescription();}
    void setText(String value){
        if(!status.equals(value)){status=value;invalidate();updateDescription();}
    }
    void setConnection(String value,int color){
        if(!connection.equals(value)||connectionColor!=color){connection=value;connectionColor=color;invalidate();updateDescription();}
    }
    private void updateDescription(){setContentDescription("SoundLive-NDI, "+reader+", "+output+", "+group+", "+status+", "+connection);}
    private static String text(JSONObject obj,String key){
        Object raw=obj==null?null:obj.opt(key);
        if(!(raw instanceof String))return "";
        String s=((String)raw).trim();
        if(s.length()>80)s=s.substring(0,80);
        for(int i=0;i<s.length();i++)if(Character.isISOControl(s.charAt(i)))return "";
        return s;
    }
    void setDetails(JSONObject details,String fallback){
        String signature=details==null?"":details.toString();
        if(signature.equals(lastDetails)&&java.util.Objects.equals(fallback,lastFallback))return;
        lastDetails=signature;lastFallback=fallback;
        String name=text(details,"name");
        reader=!name.isEmpty()?name:fallback!=null&&!fallback.trim().isEmpty()?fallback:Build.MODEL;
        String g=text(details,"group");
        group=g.isEmpty()?"":"Groupe · "+g;
        String screen=text(details==null?null:details.optJSONObject("output_names"),"0");
        output=screen.isEmpty()?"":"Écran 1 ("+screen+")";
        qr=null;
        if(details!=null){
            JSONArray matrix=details.optJSONArray("qr_matrix");
            if(matrix==null)matrix=details.optJSONArray("qr");
            JSONObject outputs=details.optJSONObject("qr_outputs");
            if(matrix!=null&&(outputs==null||outputs.optBoolean("0",false))){
                int count=matrix.length();
                if(count>=21&&count<=57&&(count-21)%4==0){
                    String[] rows=new String[count];boolean valid=true;
                    for(int i=0;i<count;i++){
                        Object row=matrix.opt(i);
                        if(!(row instanceof String)||((String)row).length()!=count||!((String)row).matches("[01]+")){valid=false;break;}
                        rows[i]=(String)row;
                    }
                    if(valid)qr=rows;
                }
            }
        }
        invalidate();updateDescription();
    }
    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH){
        super.onSizeChanged(w,h,oldW,oldH);
        background=new LinearGradient(0,0,Math.max(1,w),Math.max(1,h),
            new int[]{0xff230c11,0xff100e11,0xff08080a},new float[]{0f,.46f,1f},Shader.TileMode.CLAMP);
    }
    private void line(Canvas c,String text,float x,float y,float size,int color,boolean bold,float width){
        p.setColor(color);p.setTextAlign(Paint.Align.CENTER);
        p.setTypeface(bold?Typeface.create("sans-serif",Typeface.BOLD):Typeface.create("sans-serif",Typeface.NORMAL));
        p.setTextSize(size);float measured=p.measureText(text);
        if(measured>width)p.setTextSize(size*width/measured);
        c.drawText(text,x,y-(p.ascent()+p.descent())/2,p);
    }
    @Override protected void onDraw(Canvas c){
        super.onDraw(c);
        int w=getWidth(),h=getHeight();if(w<=0||h<=0)return;
        p.setShader(background);c.drawRect(0,0,w,h,p);p.setShader(null);
        float scale=Math.min(w/900f,h/600f),x=w/2f;
        float content=76+16+48+(!output.isEmpty()?30:0)+(!group.isEmpty()?30:0)+40+29+28+28+(qr!=null?246:0);
        float y=(h-content*scale)/2f, maxWidth=w*.86f;
        line(c,"SoundLive-NDI",x,y+38*scale,61*scale,Color.WHITE,true,maxWidth);y+=76*scale;
        p.setColor(0xffd93249);c.drawRoundRect(x-32*scale,y+3*scale,x+32*scale,y+8*scale,3*scale,3*scale,p);y+=16*scale;
        line(c,reader,x,y+24*scale,37*scale,Color.WHITE,true,maxWidth);y+=48*scale;
        if(!output.isEmpty()){line(c,output,x,y+15*scale,24*scale,PINK,false,maxWidth);y+=30*scale;}
        if(!group.isEmpty()){line(c,group,x,y+15*scale,24*scale,PINK,false,maxWidth);y+=30*scale;}
        line(c,status,x,y+20*scale,29*scale,SOFT,false,maxWidth);y+=40*scale;
        line(c,connection,x,y+14.5f*scale,20*scale,connectionColor,false,maxWidth);y+=29*scale;
        line(c,"Version du lecteur "+BuildConfig.VERSION_NAME,x,y+14*scale,21*scale,SOFT,false,maxWidth);y+=28*scale;
        line(c,"© 2026 Société SoundLive",x,y+14*scale,21*scale,SOFT,false,maxWidth);y+=28*scale;
        if(qr!=null){
            int count=qr.length,module=Math.max(1,(int)(212*scale)/(count+8)),side=(count+8)*module;
            int left=Math.round(x-side/2f),top=Math.round(y+(220*scale-side)/2);
            p.setAntiAlias(false);p.setColor(Color.WHITE);c.drawRect(left,top,left+side,top+side,p);
            p.setColor(Color.BLACK);
            for(int r=0;r<count;r++)for(int col=0;col<count;col++)if(qr[r].charAt(col)=='1'){
                int a=left+(col+4)*module,b=top+(r+4)*module;c.drawRect(a,b,a+module,b+module,p);
            }
            p.setAntiAlias(true);
            line(c,"Scanner pour ouvrir le tableau de régie",x,y+233*scale,21*scale,0xfff0dce2,false,maxWidth);
        }
    }
}
