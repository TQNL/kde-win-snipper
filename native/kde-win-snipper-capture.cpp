// Native KWin ScreenShot2 capture helper for kde-win-snipper.
// Uses org.kde.KWin.ScreenShot2 directly over D-Bus pipe so captures run in
// ~25-45 ms at full native physical resolution with zero portal prompts.
//
// Usage:
//   kde-win-snipper-capture workspace <out_path> [--cursor] [--raw]
//   kde-win-snipper-capture active-window <out_path> [--cursor] [--raw]
//   kde-win-snipper-capture interactive-window <out_path> [--cursor] [--raw]

#include <QCoreApplication>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusReply>
#include <QDBusUnixFileDescriptor>
#include <QDataStream>
#include <QFile>
#include <QImage>
#include <QJsonDocument>
#include <QJsonObject>
#include <QVariantMap>

#include <cstdint>
#include <iostream>
#include <thread>
#include <unistd.h>
#include <vector>

namespace {

QImage::Format qimageFormatFromKWin(uint32_t fmt) {
    // KWin ScreenShot2 sends Qt QImage::Format integer values.
    return static_cast<QImage::Format>(fmt);
}

bool readAllFd(int fd, QByteArray &out) {
    char buf[1 << 18];
    while (true) {
        ssize_t n = ::read(fd, buf, sizeof(buf));
        if (n > 0) {
            out.append(buf, static_cast<qsizetype>(n));
        } else if (n == 0) {
            return true;
        } else if (errno == EINTR) {
            continue;
        } else {
            return false;
        }
    }
}

} // namespace

int main(int argc, char *argv[]) {
    QCoreApplication app(argc, argv);

    QStringList args = app.arguments();
    if (args.size() < 3) {
        std::cerr << "Usage: kde-win-snipper-capture <workspace|active-window|interactive-window> <out_path> [--cursor] [--raw]\n";
        return 2;
    }

    const QString mode = args.at(1);
    const QString outPath = args.at(2);
    const bool includeCursor = args.contains("--cursor");
    const bool rawMode = args.contains("--raw");

    int pipeFds[2];
    if (::pipe(pipeFds) != 0) {
        std::cerr << "pipe() failed\n";
        return 1;
    }

    QVariantMap options;
    options.insert("native-resolution", true);
    options.insert("include-cursor", includeCursor);
    options.insert("include-decoration", true);
    options.insert("include-shadow", true);

    QDBusMessage call;
    if (mode == "workspace") {
        call = QDBusMessage::createMethodCall(
            "org.kde.KWin",
            "/org/kde/KWin/ScreenShot2",
            "org.kde.KWin.ScreenShot2",
            "CaptureWorkspace"
        );
        call << options << QVariant::fromValue(QDBusUnixFileDescriptor(pipeFds[1]));
    } else if (mode == "active-window") {
        call = QDBusMessage::createMethodCall(
            "org.kde.KWin",
            "/org/kde/KWin/ScreenShot2",
            "org.kde.KWin.ScreenShot2",
            "CaptureActiveWindow"
        );
        call << options << QVariant::fromValue(QDBusUnixFileDescriptor(pipeFds[1]));
    } else if (mode == "interactive-window") {
        call = QDBusMessage::createMethodCall(
            "org.kde.KWin",
            "/org/kde/KWin/ScreenShot2",
            "org.kde.KWin.ScreenShot2",
            "CaptureInteractive"
        );
        call << static_cast<uint32_t>(0) << options << QVariant::fromValue(QDBusUnixFileDescriptor(pipeFds[1]));
    } else {
        ::close(pipeFds[0]);
        ::close(pipeFds[1]);
        std::cerr << "Unknown mode: " << mode.toStdString() << "\n";
        return 2;
    }

    // Close our copy of the write end right after QDBusUnixFileDescriptor dups it
    ::close(pipeFds[1]);

    // Drain the pipe on a reader thread concurrently with the D-Bus call so KWin
    // never blocks on the 64 KiB Linux pipe buffer while streaming 16+ MiB frames.
    QByteArray pixels;
    pixels.reserve(16 * 1024 * 1024);
    bool okRead = false;
    std::thread reader([&]() {
        okRead = readAllFd(pipeFds[0], pixels);
        ::close(pipeFds[0]);
    });

    QDBusMessage reply = QDBusConnection::sessionBus().call(call, QDBus::Block, 30000);
    // Drop our local copy of the write FD inside `call` so reader always sees EOF cleanly.
    call = QDBusMessage();
    if (reply.type() == QDBusMessage::ErrorMessage) {
        reader.join();
        std::cerr << "DBus error: " << reply.errorName().toStdString()
                  << ": " << reply.errorMessage().toStdString() << "\n";
        return 1;
    }

    if (reply.arguments().isEmpty()) {
        reader.join();
        std::cerr << "Empty ScreenShot2 reply\n";
        return 1;
    }

    QVariantMap meta;
    const QVariant &arg0 = reply.arguments().at(0);
    if (arg0.canConvert<QVariantMap>()) {
        meta = arg0.toMap();
    } else if (arg0.userType() == qMetaTypeId<QDBusArgument>()) {
        arg0.value<QDBusArgument>() >> meta;
    }

    const int width = meta.value("width").toInt();
    const int height = meta.value("height").toInt();
    const int stride = meta.value("stride").toInt();
    const uint32_t formatVal = meta.value("format").toUInt();
    const double scale = meta.value("scale", 1.0).toDouble();

    reader.join();

    if (!okRead || width <= 0 || height <= 0 || stride <= 0 || pixels.size() < stride * height) {
        std::cerr << "Invalid screenshot payload: w=" << width << " h=" << height
                  << " stride=" << stride << " bytes=" << pixels.size() << "\n";
        return 1;
    }

    const QImage::Format fmt = qimageFormatFromKWin(formatVal);
    if (rawMode) {
        // Ultra-fast binary format: "KSNP" + 4x uint32 (w, h, stride, qt_format) + double scale + raw bytes
        QFile f(outPath);
        if (!f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
            std::cerr << "Cannot open output file\n";
            return 1;
        }
        QDataStream ds(&f);
        ds.setByteOrder(QDataStream::LittleEndian);
        f.write("KSNP", 4);
        ds << static_cast<quint32>(width)
           << static_cast<quint32>(height)
           << static_cast<quint32>(stride)
           << static_cast<quint32>(formatVal)
           << static_cast<double>(scale);
        f.write(pixels.constData(), static_cast<qint64>(stride) * height);
        f.close();
    } else {
        QImage img(
            reinterpret_cast<const uchar *>(pixels.constData()),
            width,
            height,
            stride,
            fmt
        );
        if (img.isNull() || !img.save(outPath, "PNG")) {
            std::cerr << "Failed to save PNG (fmt=" << formatVal << ")\n";
            return 1;
        }
    }

    QJsonObject outMeta;
    outMeta.insert("width", width);
    outMeta.insert("height", height);
    outMeta.insert("stride", stride);
    outMeta.insert("format", static_cast<int>(formatVal));
    outMeta.insert("scale", scale);
    std::cout << QJsonDocument(outMeta).toJson(QJsonDocument::Compact).toStdString() << "\n";
    return 0;
}
