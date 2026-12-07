package fr.soundlive.tv;

import android.graphics.Bitmap;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.zip.CRC32;
import java.util.zip.DeflaterOutputStream;

/** Exact RGB8 non-interlaced PNG format required by the regie preview API. */
final class PreviewPng {
    private PreviewPng(){}
    static byte[] encode(Bitmap image)throws IOException{
        int w=image.getWidth(),h=image.getHeight();
        if(w<1||w>240||h<1||h>135)throw new IOException("Dimensions d’aperçu invalides");
        int[] pixels=new int[w*h];
        image.getPixels(pixels,0,w,0,0,w,h);
        ByteArrayOutputStream compressed=new ByteArrayOutputStream();
        try(DeflaterOutputStream z=new DeflaterOutputStream(compressed)){
            byte[] row=new byte[1+w*3];
            for(int y=0;y<h;y++){
                for(int x=0;x<w;x++){
                    int v=pixels[y*w+x],i=1+x*3;
                    row[i]=(byte)(v>>16);row[i+1]=(byte)(v>>8);row[i+2]=(byte)v;
                }
                z.write(row);
            }
        }
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        DataOutputStream out=new DataOutputStream(bytes);
        out.write(new byte[]{(byte)137,80,78,71,13,10,26,10});
        ByteArrayOutputStream header=new ByteArrayOutputStream();
        DataOutputStream ihdr=new DataOutputStream(header);
        ihdr.writeInt(w);ihdr.writeInt(h);ihdr.write(new byte[]{8,2,0,0,0});
        chunk(out,"IHDR",header.toByteArray());
        chunk(out,"IDAT",compressed.toByteArray());
        chunk(out,"IEND",new byte[0]);out.flush();
        if(bytes.size()>160*1024)throw new IOException("Aperçu trop volumineux");
        return bytes.toByteArray();
    }
    private static void chunk(DataOutputStream out,String type,byte[] body)throws IOException{
        byte[] name=type.getBytes(StandardCharsets.US_ASCII);
        CRC32 crc=new CRC32();crc.update(name);crc.update(body);
        out.writeInt(body.length);out.write(name);out.write(body);out.writeInt((int)crc.getValue());
    }
}
