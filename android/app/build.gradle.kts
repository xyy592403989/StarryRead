plugins {
    id("com.android.application")
}

val keystorePath = System.getenv("ANDROID_KEYSTORE_PATH") ?: ""
val keystoreFile = if (keystorePath.isNotBlank()) file(keystorePath) else file("release.p12")
val keystorePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD") ?: ""
val keystoreAlias = System.getenv("ANDROID_KEY_ALIAS") ?: "starryread"
val keystoreKeyPassword = System.getenv("ANDROID_KEY_PASSWORD") ?: keystorePassword

android {
    namespace = "top.dtswyzy.novelbox"
    compileSdk = 34

    defaultConfig {
        applicationId = "top.dtswyzy.novelbox"
        minSdk = 21
        targetSdk = 34
        versionCode = 131
        versionName = "1.21.1"
        // 首次安装不再内置服务器地址，由用户在连接页填写
        val publicUrl = (project.findProperty("PUBLIC_URL") as String?) ?: ""
        buildConfigField("String", "PUBLIC_URL", "\"$publicUrl\"")
    }

    signingConfigs {
        create("official") {
            if (keystoreFile.exists()) {
                storeFile = keystoreFile
                storeType = "PKCS12"
                storePassword = keystorePassword
                keyAlias = keystoreAlias
                keyPassword = keystoreKeyPassword
            }
        }
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // CI 注入了正式证书就用 official；当前仓库不再提交私钥，未注入时退回 debug 签名保证能出包
            signingConfig = if (keystoreFile.exists() && keystorePassword.isNotBlank())
                signingConfigs.getByName("official") else signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // 输出文件名：StarryRead-<版本>-release.apk（GitHub 不支持中文资产名，用拼音）
    applicationVariants.all {
        outputs.all {
            val impl = this as com.android.build.gradle.internal.api.BaseVariantOutputImpl
            impl.outputFileName = "StarryRead-${defaultConfig.versionName}-release.apk"
        }
    }
}

dependencies {
    implementation("androidx.core:core:1.12.0")
}

// 把前端打包进 APK，断网时用内置离线页读书
val copyWebAssets = tasks.register<Copy>("copyWebAssets") {
    from("../../app/static") {
        include("core.js", "tts.js", "app.js", "source-reader.js", "style.css", "offline.html", "s2t.json")
    }
    into("src/main/assets/web")
}
tasks.named("preBuild") { dependsOn(copyWebAssets) }
