// Build-time only. Use the Windows PNG decoder for the pixel wordmark, and
// produce the ZIP consumed by the portable launcher with the same zip library.
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Compression;

internal static class WindowsAssets {
    static void Icon(Bitmap source, int size, string path) {
        using (var image = new Bitmap(size, size, PixelFormat.Format32bppArgb)) {
            using (var g = Graphics.FromImage(image)) {
                double scale = Math.Min((double)size / source.Width, (double)size / source.Height);
                g.InterpolationMode = scale < 1 ? InterpolationMode.HighQualityBicubic : InterpolationMode.NearestNeighbor;
                g.PixelOffsetMode = scale < 1 ? PixelOffsetMode.HighQuality : PixelOffsetMode.Half;
                int w = Math.Max(1,(int)Math.Round(source.Width*scale));
                int h = Math.Max(1,(int)Math.Round(source.Height*scale));
                g.DrawImage(source,(size-w)/2,(size-h)/2,w,h);
            }
            double radius = size/8.0;
            for (int y=0; y<radius; ++y)
                for (int x=0; x<radius; ++x) {
                    double dx=radius-x-0.5, dy=radius-y-0.5;
                    double coverage=Math.Max(0, radius+0.5-Math.Sqrt(dx*dx+dy*dy));
                    if (coverage>=1) continue;
                    foreach (int px in new int[] {x, size-1-x})
                        foreach (int py in new int[] {y, size-1-y}) {
                            Color c=image.GetPixel(px,py);
                            image.SetPixel(px,py, Color.FromArgb((int)Math.Round(c.A*coverage),c));
                        }
                }
            image.Save(Path.Combine(path,size+".png"), ImageFormat.Png);
        }
    }

    static void Archive(string root, string output) {
        string[] files=Directory.GetFiles(root,"*",SearchOption.AllDirectories);
        Array.Sort(files,StringComparer.Ordinal);
        using (var archive=ZipFile.Open(output,ZipArchiveMode.Create))
            foreach (string file in files) {
                string entry=file.Substring(root.Length+1).Replace('\\','/');
                archive.CreateEntryFromFile(file,entry,CompressionLevel.Optimal);
            }
    }

    static int Main(string[] args) {
        if (args.Length==3 && args[0]=="zip") {
            Archive(args[1],args[2]);
            return 0;
        }
        if (args.Length!=5 || args[0]!="art") return 2;
        using (var source=new Bitmap(args[1]))
            foreach (string size in args[2].Split(',')) Icon(source,Int32.Parse(size),args[3]);
        using (var bitmap=new Bitmap(args[4]))
            for (int y=0; y<bitmap.Height; ++y) {
                char[] row=new char[bitmap.Width];
                for (int x=0; x<bitmap.Width; ++x) {
                    Color c=bitmap.GetPixel(x,y);
                    row[x]=(c.A>0 && c.R<128) ? '1' : '0';
                }
                Console.WriteLine(row);
            }
        return 0;
    }
}
