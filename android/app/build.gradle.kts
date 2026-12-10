plugins {
    id("com.android.application")
}

android {
    namespace = "top.dtswyzy.novelbox"
    compileSdk = 34

    defaultConfig {
        applicationId = "top.dtswyzy.novelbox"
        minSdk = 21
        targetSdk = 34
        versionCode = 103
        versionName = "1.16.8"
        // 首次安装默认连的服务器地址，可在 gradle.properties 里改 PUBLIC_URL
        val publicUrl = (project.findProperty("PUBLIC_URL") as String?) ?: "http://192.168.1.99:8090"
        buildConfigField("String", "PUBLIC_URL", "\"$publicUrl\"")
    }

    signingConfigs {
        create("official") {
            // 固定签名证书（随仓库一起提交），保证每次构建签名一致，可直接覆盖升级
            storeFile = file("fanqieshucheng.p12")
            storeType = "PKCS12"
            storePassword = "Fanqie2026Store"
            keyAlias = "fanqie"
            keyPassword = "Fanqie2026Store"
        }
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("official")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // 输出文件名：FanQieShuCheng-<版本>-release.apk（GitHub 不支持中文资产名，用拼音）
    applicationVariants.all {
        outputs.all {
            val impl = this as com.android.build.gradle.internal.api.BaseVariantOutputImpl
            impl.outputFileName = "FanQieShuCheng-${defaultConfig.versionName}-release.apk"
        }
    }
}

dependencies {
    implementation("androidx.core:core:1.12.0")
}

// 把前端打包进 APK，断网时用内置离线页读书
val copyWebAssets = tasks.register<Copy>("copyWebAssets") {
    from("../../app/static") {
        include("core.js", "tts.js", "app.js", "style.css", "offline.html", "s2t.json")
    }
    into("src/main/assets/web")
}
tasks.named("preBuild") { dependsOn(copyWebAssets) }
