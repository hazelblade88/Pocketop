package com.naveen.pocketop;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.HashSet;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** Answers only the adb shell (the PC). Other apps on the phone are refused. */
public class Bridge extends ContentProvider {
    private static void checkCaller() {
        int uid = Binder.getCallingUid();
        if (uid != 2000 && uid != 0) throw new SecurityException("adb only");
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        checkCaller();
        if (!"/icons".equals(uri.getPath()) || !"r".equals(mode)) throw new FileNotFoundException();
        try {
            final ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
            new Thread(new Runnable() {
                public void run() {
                    writeIcons(pipe[1]);
                }
            }).start();
            return pipe[0];
        } catch (IOException error) {
            throw new FileNotFoundException(error.getMessage());
        }
    }

    private void writeIcons(ParcelFileDescriptor end) {
        PackageManager packages = getContext().getPackageManager();
        Intent launcher = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        HashSet<String> done = new HashSet<String>();
        try (ZipOutputStream zip = new ZipOutputStream(new ParcelFileDescriptor.AutoCloseOutputStream(end))) {
            for (ResolveInfo info : packages.queryIntentActivities(launcher, 0)) {
                String name = info.activityInfo.packageName;
                if (!done.add(name)) continue;
                Drawable icon = info.loadIcon(packages);
                Bitmap bitmap = Bitmap.createBitmap(144, 144, Bitmap.Config.ARGB_8888);
                icon.setBounds(0, 0, 144, 144);
                icon.draw(new Canvas(bitmap));
                zip.putNextEntry(new ZipEntry(name + ".png"));
                bitmap.compress(Bitmap.CompressFormat.PNG, 100, zip);
                zip.closeEntry();
                bitmap.recycle();
            }
        } catch (IOException ignored) {
            // the PC closed the connection
        }
    }

    @Override
    public Bundle call(String method, String arg, Bundle extras) {
        checkCaller();
        Bundle result = new Bundle();
        if ("torch".equals(method)) {
            try {
                CameraManager cameras = (CameraManager) getContext().getSystemService("camera");
                for (String id : cameras.getCameraIdList()) {
                    Boolean flash = cameras.getCameraCharacteristics(id).get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
                    if (Boolean.TRUE.equals(flash)) {
                        cameras.setTorchMode(id, "on".equals(arg));
                        result.putBoolean("ok", true);
                        break;
                    }
                }
            } catch (Exception error) {
                result.putString("error", error.toString());
            }
        }
        return result;
    }

    @Override
    public Cursor query(Uri u, String[] p, String s, String[] a, String o) { return null; }
    @Override
    public String getType(Uri uri) { return null; }
    @Override
    public Uri insert(Uri uri, ContentValues values) { return null; }
    @Override
    public int delete(Uri uri, String s, String[] a) { return 0; }
    @Override
    public int update(Uri uri, ContentValues v, String s, String[] a) { return 0; }
}
