package fr.soundlive.tv;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;
import java.io.File;
import java.io.IOException;

final class TvImage {
    private TvImage() {}

    static Bitmap decode(File file)throws IOException{
        int orientation=ExifInterface.ORIENTATION_NORMAL;
        try{
            ExifInterface exif=new ExifInterface(file.getAbsolutePath());
            orientation=exif.getAttributeInt(ExifInterface.TAG_ORIENTATION,ExifInterface.ORIENTATION_NORMAL);
        }catch(IOException|RuntimeException ignored){
            // A valid image without readable metadata is displayed as stored.
        }
        BitmapFactory.Options bounds=new BitmapFactory.Options();
        bounds.inJustDecodeBounds=true;
        BitmapFactory.decodeFile(file.getAbsolutePath(),bounds);
        if(bounds.outWidth<1||bounds.outHeight<1)throw new IOException("Image non prise en charge");
        boolean swap=orientation>=ExifInterface.ORIENTATION_TRANSPOSE&&orientation<=ExifInterface.ORIENTATION_ROTATE_270;
        int width=swap?bounds.outHeight:bounds.outWidth;
        int height=swap?bounds.outWidth:bounds.outHeight;
        BitmapFactory.Options opt=new BitmapFactory.Options();
        opt.inSampleSize=1;
        while(width/opt.inSampleSize>3840||height/opt.inSampleSize>2160)opt.inSampleSize*=2;
        Bitmap raw=BitmapFactory.decodeFile(file.getAbsolutePath(),opt);
        if(raw==null)throw new IOException("Image non prise en charge");
        Matrix transform=orientationMatrix(orientation);
        if(transform.isIdentity())return raw;
        try{
            Bitmap corrected=Bitmap.createBitmap(raw,0,0,raw.getWidth(),raw.getHeight(),transform,true);
            if(corrected!=raw)raw.recycle();
            return corrected;
        }catch(RuntimeException|OutOfMemoryError e){
            raw.recycle();
            throw new IOException("Correction de l’orientation impossible",e);
        }
    }

    static Matrix orientationMatrix(int orientation){
        Matrix m=new Matrix();
        switch(orientation){
            case ExifInterface.ORIENTATION_FLIP_HORIZONTAL:
                m.setScale(-1f,1f);break;
            case ExifInterface.ORIENTATION_ROTATE_180:
                m.setRotate(180f);break;
            case ExifInterface.ORIENTATION_FLIP_VERTICAL:
                m.setScale(1f,-1f);break;
            case ExifInterface.ORIENTATION_TRANSPOSE:
                m.setRotate(90f);m.postScale(-1f,1f);break;
            case ExifInterface.ORIENTATION_ROTATE_90:
                m.setRotate(90f);break;
            case ExifInterface.ORIENTATION_TRANSVERSE:
                m.setRotate(270f);m.postScale(-1f,1f);break;
            case ExifInterface.ORIENTATION_ROTATE_270:
                m.setRotate(270f);break;
            default:
                break;
        }
        return m;
    }
}
