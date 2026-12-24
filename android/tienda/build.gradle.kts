// La app de Google Play: el mismo código que android/nidus.apk más los anuncios de AdMob. Se compila en GitHub Actions (.github/workflows/apps.yml).
// Con -Pprueba usa los códigos de prueba de Google; sin él, los de herramientas/admob.json, y sin códigos sale sin anuncios.
import groovy.json.JsonSlurper

plugins {
    id("com.android.application") version "9.5.3"
}

fun leer(ruta: String) = JsonSlurper().parse(file(ruta)) as Map<*, *>

val prueba = providers.gradleProperty("prueba").isPresent
val version = leer("../apk.json")["version"] as Int
val admob = leer("../../herramientas/admob.json").let { (if (prueba) it["prueba"] as Map<*, *> else it)["android"] as Map<*, *> }
val codigos = listOf("app" to "~", "banner" to "/", "completo" to "/").associate { (nombre, signo) ->
    val c = admob[nombre] as String
    require(c.isEmpty() || Regex("ca-app-pub-\\d{16}$signo\\d{10}").matches(c)) { "El código «$nombre» de admob.json no tiene la forma de los de AdMob." }
    nombre to c
}
require(codigos.values.all { it.isEmpty() } || codigos.values.none { it.isEmpty() }) { "En admob.json faltan códigos de Android: van los tres o ninguno." }

android {
    namespace = "net.qhero.nidus"
    compileSdk = 36
    defaultConfig {
        applicationId = "net.qhero.nidus"
        minSdk = 29
        targetSdk = 36
        versionCode = version
        versionName = "1.$version"
        manifestPlaceholders["admobApp"] = codigos.getValue("app")
        for ((nombre, c) in codigos) buildConfigField("String", "ADMOB_${nombre.uppercase()}", "\"$c\"")
    }
    buildFeatures { buildConfig = true }
    bundle { language { enableSplit = false } }   // todos los idiomas dentro: Android 13 deja elegir uno distinto al del teléfono
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    flavorDimensions += "donde"
    productFlavors { create("tienda") { dimension = "donde" } }
    sourceSets {
        getByName("main") {
            manifest.srcFile("../AndroidManifest.xml")
            java.setSrcDirs(listOf("../src"))
            res.setSrcDirs(listOf("../res"))
        }
        getByName("tienda") {
            manifest.srcFile("AndroidManifest.xml")
            java.setSrcDirs(listOf("src"))
            res.setSrcDirs(listOf("res"))       // aquí red.xml sustituye al de la app directa
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // la de verdad sale sin firmar: la clave no está en GitHub (la firma herramientas/apk.py --firmar)
            if (prueba) signingConfig = signingConfigs.getByName("debug")
        }
    }
    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }
    packaging { resources.excludes += listOf("META-INF/*.version", "META-INF/LICENSE*", "kotlin/**", "DebugProbesKt.bin") }
}

dependencies {
    implementation("com.google.android.libraries.ads.mobile.sdk:ads-mobile-sdk:1.7.0")
    implementation("com.google.android.ump:user-messaging-platform:4.0.0")
}
